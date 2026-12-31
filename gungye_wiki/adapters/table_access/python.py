"""Tables used by Python code: SQL text, SQLAlchemy and Django models.

A class counts as a model only when its bases lead to the framework. What a statement touches
through an object whose class the code does not show is a gap. Not seen: rows that SQLAlchemy or
Django loads when an attribute is read.
"""

from __future__ import annotations

import ast
import warnings
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import count

from gungye_wiki.adapters.route_map.python_clients import _Module, _Param, code_lines
from gungye_wiki.adapters.route_map.ts_values import Value
from gungye_wiki.adapters.table_access.python_models import DJANGO, LIBRARY, SQLALCHEMY, Model, Models, Names, Relation
from gungye_wiki.adapters.table_access.sql import VERSION as SQL_VERSION
from gungye_wiki.adapters.table_access.sql import hole, looks_like_sql, may_do_more, only_holes, read_sql, rel_of
from gungye_wiki.adapters.table_access.sql_values import sql_at

from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.signs import is_word
from gungye_wiki.domain.table_access import (
    CALL,
    CREATE,
    DEFAULT_BASE,
    DELETE,
    EITHER,
    READ,
    UPDATE,
    WRITE,
    Access,
    NamedAt,
    Spot,
    TableUse,
    Unsure,
    mark,
)

READS = {"python": (
    "sqlalchemy", "django.db", "sqlite3", "psycopg", "asyncpg", "pymysql")}  # the libraries it reads, as adapters/libraries/known.toml names them

_RUNS = frozenset("execute executemany executescript exec_driver_sql copy_expert read_sql read_sql_query fetch fetchrow fetchval fetch_all fetch_one raw".split())
_ALWAYS_SQL = frozenset("execute executemany executescript exec_driver_sql copy_expert".split())
_FILLS = {"copy_from": 1, "to_sql": 0, "copy_to_table": 0, "copy_records_to_table": 0}  # which argument of a call that fills a table is its name
_DRIVERS = {
    "sqlite3": "sqlite", "aiosqlite": "sqlite", "psycopg": "postgres", "psycopg2": "postgres", "asyncpg": "postgres",
    "pymysql": "mysql", "MySQLdb": "mysql", "mysql": "mysql", "aiomysql": "mysql", "asyncmy": "mysql",
    "sqlalchemy": SQLALCHEMY, "flask_sqlalchemy": SQLALCHEMY, "django": DJANGO,
}
_WRAPS_TEXT = frozenset({"sqlalchemy.text", "sqlalchemy.sql.text", "sqlalchemy.sql.expression.text", "textwrap.dedent", "inspect.cleandoc"})

# Django
_DJANGO_EFFECTS = {
    "create": (CREATE,), "bulk_create": (CREATE,), "update": (UPDATE,), "bulk_update": (UPDATE,), "delete": (DELETE,),
    "get_or_create": (CREATE,), "update_or_create": (CREATE, UPDATE),
}
_DJANGO_BOTH = frozenset("get_or_create update_or_create".split())
_DJANGO_WRITES = frozenset(_DJANGO_EFFECTS) - _DJANGO_BOTH
_ONE = frozenset("get first last earliest latest create".split())
_LOOKUP_NAMES = frozenset("select_related prefetch_related values values_list order_by only defer distinct".split())
_LOADS = frozenset("select_related prefetch_related".split())
_DJANGO_KNOWN = _DJANGO_WRITES | _DJANGO_BOTH | _ONE | _LOOKUP_NAMES | frozenset(
    """all filter exclude annotate alias aggregate count exists in_bulk iterator none reverse using raw union intersection
    difference select_for_update extra dates datetimes explain contains db_manager get_queryset as_manager []""".split())
_LOOKUPS = frozenset(
    """exact iexact contains icontains in gt gte lt lte startswith istartswith endswith iendswith range date year month day
    week week_day quarter time hour minute second isnull regex iregex id pk""".split())

# SQLAlchemy
_STATEMENTS = {"select": READ, "insert": CREATE, "update": UPDATE, "delete": DELETE}
_INSERT_OR_UPDATE = frozenset("on_conflict_do_update on_duplicate_key_update".split())
_SESSIONS = frozenset({
    "sqlalchemy.orm.Session", "sqlalchemy.orm.session.Session", "sqlalchemy.orm.scoped_session",
    "sqlalchemy.ext.asyncio.AsyncSession", "sqlalchemy.ext.asyncio.session.AsyncSession"})
_SESSION_MAKERS = frozenset({
    "sqlalchemy.orm.sessionmaker", "sqlalchemy.orm.scoped_session", "sqlalchemy.ext.asyncio.async_sessionmaker"})
_SESSION_WRITES = {
    "add": WRITE, "add_all": WRITE, "merge": WRITE, "bulk_save_objects": WRITE,  # a new row or an old one: known when it runs
    "delete": DELETE, "bulk_insert_mappings": CREATE, "bulk_update_mappings": UPDATE,
}
_RELATION_USERS = frozenset(
    "join outerjoin joinedload selectinload subqueryload contains_eager immediateload lazyload with_parent".split())
_SQLALCHEMY_ONE = frozenset("first one one_or_none scalar scalar_one scalar_one_or_none get".split())
Link = tuple[str, "ast.Call | None"]


@dataclass(frozen=True)
class _Around:
    file: str
    name: str
    lines: tuple[int, int]


def _value(given: ast.AST) -> str | None:
    if isinstance(given, ast.Constant):
        return str(given.value)
    return CALL if isinstance(given, ast.Call) else None


def _marked(call: ast.Call | None) -> str:
    """` deleted_at` for `update(deleted_at=now())` and `values({"deleted_at": now()})`, see `mark`."""
    if call is None:
        return ""
    pairs = [(k.arg, _value(k.value)) for k in call.keywords if k.arg]
    for given in call.args[:1]:
        if isinstance(given, ast.Dict):
            for key, value in zip(given.keys, given.values, strict=True):
                name = key.value if isinstance(key, ast.Constant) else key.attr if isinstance(key, ast.Attribute) else ""
                pairs.append((str(name), _value(value)))
    return mark(pairs)


def _bare(node: ast.AST) -> ast.AST:
    return node.value if isinstance(node, (ast.Await, ast.Starred)) else node


def unroll(node: ast.AST) -> tuple[ast.AST, list[Link]]:
    """`a.b.c(x)[0]` -> `a` and its steps: ("b", None), ("c", call), ("[]", None)."""
    links: list[Link] = []
    node = _bare(node)
    while True:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            links.append((node.func.attr, node))
            node = _bare(node.func.value)
        elif isinstance(node, ast.Attribute):
            links.append((node.attr, None))
            node = _bare(node.value)
        elif isinstance(node, ast.Subscript):
            links.append(("[]" if not isinstance(node.slice, ast.Slice) else "all", None))
            node = _bare(node.value)
        else:
            return node, links[::-1]


def _sites(line: list[str]) -> int:
    """`x.execute(`, `x.query(`, `Order.objects.`, `select(Order`, `__tablename__`"""
    return sum(
        before == "." and (name in ("execute", "executemany", "executescript", "query") and sign == "(" or name == "objects" and sign == ".")
        or name in ("select", "insert", "update", "delete") and sign == "(" and after[:1].isupper() or name == "__tablename__"
        for before, name, sign, after in zip(["", *line], line, [*line[1:], ""], [*line[2:], "", ""]))


class PythonTableReader:
    name = "python-tables"
    version = f"3+{SQL_VERSION}"

    def language(self, rel_path: str) -> str | None:
        return "python" if rel_path.endswith(".py") else None

    def count_sites(self, files: dict[str, str]) -> int:
        return sum(_sites(line) for source in files.values() for line in code_lines(source))

    def read(self, files: dict[str, str]) -> TableUse:
        use, modules = TableUse(), {}
        for name, content in one_by_one(sorted(files.items())):
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", SyntaxWarning)
                    modules[name] = _Module(ast.parse(content))
                use.files += 1
            except (SyntaxError, ValueError, RecursionError):
                use.unread[name] = "parse_error: syntax error"
        _Reader(modules, use).run()
        use.accesses, use.unsure = list(dict.fromkeys(use.accesses)), list(dict.fromkeys(use.unsure))
        return use


class _Reader:
    def __init__(self, modules: dict[str, _Module], use: TableUse) -> None:
        self.use = use
        self.numbers = count()  # of the holes in a text
        self.names = Names(modules)
        self.models = Models(self.names)
        self.model_users: dict[str, bool] = {}
        self.used: set[int] = set()  # string constants that a known call runs
        self.drivers = {f: self._drivers(m) for f, m in modules.items()}
        self.every_driver = set().union(*self.drivers.values()) if self.drivers else set()

    @staticmethod
    def _drivers(module: _Module) -> set[str]:
        found = set()
        for node in module.scope_of:
            if isinstance(node, ast.Import):
                found |= {_DRIVERS.get(a.name.split(".")[0], "") for a in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level:
                found.add(_DRIVERS.get((node.module or "").split(".")[0], ""))
        return found - {""}

    def run(self) -> None:
        placed = [(a, n, p) for f, m in self.names.modules.items() for a, n, p in self._nodes(f, m.tree)]
        for around, node, parent in placed:
            if isinstance(node, ast.Call) and not (isinstance(parent, ast.Attribute)):
                self._call(around, node)
            elif isinstance(node, ast.Call):
                self._sql(around, node)  # `db.execute(..).fetchall()`
            elif isinstance(node, ast.Subscript) and not isinstance(parent, ast.Attribute):
                root, links = unroll(node)
                if any(c is not None for _, c in links):
                    self._django_chain(around, node)
            elif isinstance(node, (ast.Assign, ast.AugAssign)):
                self._changed(around, node)
            elif isinstance(node, (ast.For, ast.AsyncFor)) and isinstance(node.iter, ast.Attribute):
                self._django_chain(around, node.iter)
        for around, node, parent in placed:
            if isinstance(node, (ast.Constant, ast.JoinedStr)) and not isinstance(parent, (ast.Expr, ast.JoinedStr)) and not self._ran(node):
                text = "".join(p.value if isinstance(p, ast.Constant) and isinstance(p.value, str) else hole(i)
                               for i, p in enumerate(node.values if isinstance(node, ast.JoinedStr) else [node]))
                if looks_like_sql(text):
                    self._unsure(around, node, rel_of(text), "SQL text that no known call runs")

    def _ran(self, node: ast.AST) -> bool:
        return any(id(n) in self.used for n in ast.walk(node))

    @staticmethod
    def _nodes(file: str, tree: ast.Module) -> Iterator[tuple[_Around, ast.AST, ast.AST | None]]:
        stack: list[tuple[ast.AST, ast.AST | None, tuple[str, ...], _Around]] = [(tree, None, (), _Around(file, "", (1, 1)))]
        while stack:
            node, parent, names, around = stack.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names = (*names, node.name)
                around = _Around(file, ".".join(names), (node.lineno, node.end_lineno or node.lineno))
            elif isinstance(node, ast.ClassDef):
                names = (*names, node.name)
            yield around, node, parent
            stack += [(part, node, names, around) for part in reversed(list(ast.iter_child_nodes(node)))]

    # results

    def _spot(self, around: _Around, node: ast.AST) -> Spot:
        first = node.lineno  # type: ignore[attr-defined]
        return Spot(around.file, around.name, "function", around.lines, first, getattr(node, "end_lineno", None) or first)

    def _unsure(self, around: _Around, node: ast.AST, rel: str, raw: str) -> None:
        self.use.unsure.append(Unsure(self._spot(around, node), rel, raw))

    def _emit(self, around: _Around, node: ast.AST, rel: str, model: Model, base: str = "", word: str = "", why: str = "") -> None:
        for one in (model, *model.parents):
            if one.table is None:
                self._unsure(around, node, rel, one.why or one.node.name)
            else:
                self.use.accesses.append(Access(self._spot(around, node), rel, one.table, base or one.base, one.named, word, why))

    # one call

    def _call(self, around: _Around, node: ast.Call) -> None:
        if self._sql(around, node) or self._django_chain(around, node) or self._django_other(around, node):
            return
        self._sqlalchemy(around, node)

    # SQL text

    def _text(self, file: str, node: ast.AST, seen: set[int], depth: int = 0) -> str:
        """The text with a hole for each part that is no literal; `seen` gets the literals in it."""
        if depth < 8:
            if isinstance(node, ast.Call):
                if self.names.library(file, node.func) in _WRAPS_TEXT and node.args:
                    return self._text(file, node.args[0], seen, depth + 1)
                if isinstance(node.func, ast.Attribute) and node.func.attr in ("strip", "bindparams", "rstrip", "lstrip") :
                    return self._text(file, node.func.value, seen, depth + 1)
            elif isinstance(node, (ast.Name, ast.Attribute)):
                found = self.names.target(file, node)
                if found is not None and found[0] != LIBRARY and isinstance(found[1], ast.expr):
                    return self._text(found[0], found[1], seen, depth + 1)
                bound = self.names.bound(file, node)
                if found is None and len(bound) == 1 and isinstance(bound[0], ast.expr):
                    return self._text(file, bound[0], seen, depth + 1)
            elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
                return self._text(file, node.left, seen, depth + 1) + self._text(file, node.right, seen, depth + 1)
        value: Value = self.names.value(file, node) if isinstance(node, ast.expr) else ()
        seen |= {id(n) for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        return "".join(str(p[1]) if p[0] in ("lit", "base") else hole(next(self.numbers)) for p in value)

    def _filled(self, text: str) -> str:
        """`%s` and `%(name)s` stand for values that the driver fills in."""
        made, *parts = text.replace("%s", "%()s").split("%(")
        for part in parts:
            name, end, rest = part.partition(")s")
            made += hole(next(self.numbers)) + rest if end and (not name or is_word(name)) else "%(" + part
        return made

    def _sql(self, around: _Around, node: ast.Call) -> bool:
        name = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id if isinstance(node.func, ast.Name) else ""
        if name == "callproc":
            self._unsure(around, node, EITHER, "a procedure")
            return True
        if name in _FILLS and self._fills(around, node, _FILLS[name]):
            return True
        if name not in _RUNS:
            return False
        given = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg in ("sql", "query", "statement")), None)
        if given is None or isinstance(given, ast.Starred):
            return False
        seen: set[int] = set()
        text = self._text(around.file, given, seen)
        if not looks_like_sql(text):
            why = may_do_more(text) if name in _ALWAYS_SQL or self.drivers[around.file] and not only_holes(text) else ""
            if why and not self._is_statement(around.file, given) and not self._is_ours(around.file, node.func):
                self._unsure(around, node, EITHER, why)
            return False
        self.used |= seen
        base, why = self._connection(around.file, node)
        found = read_sql(self._filled(text))
        for rel, table, word in found.uses:
            if why:
                self._unsure(around, node, rel, why)
            else:
                self.use.accesses.append(Access(self._spot(around, node), rel, table, base, said=word))
        if not why:
            self.use.statements.append(sql_at(self._spot(around, node), base, self._filled(text)))
        if found.unsure:
            self._unsure(around, node, found.open_rel(text), found.unsure)
        return True

    def _fills(self, around: _Around, node: ast.Call, at: int) -> bool:
        """`df.to_sql(name, engine)`: a table whose name is written there is found by it."""
        given = node.args[at] if len(node.args) > at else next((k.value for k in node.keywords if k.arg in ("name", "table", "table_name")), None)
        if given is None or self.names.text_of(around.file, given):
            return False
        self._unsure(around, node, WRITE, "table from a variable")
        return True

    def _is_ours(self, file: str, called: ast.AST) -> bool:
        """A function of this source, which is read where it is written."""
        found = self.names.target(file, called)
        return found is not None and found[0] != LIBRARY and isinstance(found[1], (ast.FunctionDef, ast.AsyncFunctionDef))

    def _is_statement(self, file: str, node: ast.AST, depth: int = 0) -> bool:
        """The argument is a SQLAlchemy statement, which is read where it is made."""
        root, _ = unroll(node)
        if isinstance(root, ast.Call):
            return self.names.library(file, root.func).startswith("sqlalchemy") or self.names.library(file, root.func).startswith("psycopg")
        found = self.names.target(file, root)
        if found is None:
            return False
        if found[0] == LIBRARY:
            return str(found[1]).startswith("sqlalchemy")
        return isinstance(found[1], ast.expr) and depth < 5 and (
            self.models.table_object(*found) is not None or self._is_statement(found[0], found[1], depth + 1))  # type: ignore[arg-type]

    def _connection(self, file: str, node: ast.AST) -> tuple[str, str]:
        """(connection, why it is not known) of a call that runs SQL text."""
        if (alias := self._django_alias(file, node)) is not None:
            return (f"db:{alias}", "") if alias else ("", "a connection from a variable")
        if len(self.every_driver) < 2:
            return DEFAULT_BASE, ""
        own = self.drivers[file] or self.every_driver
        if len(own) > 1:
            return "", "the source uses more than one database library"
        (one,) = own
        return (DEFAULT_BASE if one in (SQLALCHEMY, DJANGO) else f"db:{one}"), ""

    def _django_alias(self, file: str, node: ast.AST, depth: int = 0) -> str | None:
        """`connections["x"]` behind a cursor: "x"; "" when it is computed; None when there is none."""
        node = _bare(node)
        if depth > 12:
            return None
        if isinstance(node, ast.Subscript) and self.names.library(file, node.value) in ("django.db.connections", "django.db.utils.connections"):
            return self.names.text_of(file, node.slice) or ""
        if isinstance(node, ast.Call):
            return self._django_alias(file, node.func, depth + 1)
        if isinstance(node, ast.Attribute):
            return self._django_alias(file, node.value, depth + 1)
        if isinstance(node, ast.Name):
            found = self.names.target(file, node)
            if found is not None and found[0] != LIBRARY and isinstance(found[1], ast.expr):
                return self._django_alias(found[0], found[1], depth + 1)
        return None

    # what an expression holds

    def _class(self, file: str, node: ast.AST) -> Model | None:
        found = self.names.target(file, node)
        if found is None or not isinstance(found[1], ast.ClassDef):
            return None
        return self.models.of_class(found[0], found[1])

    def _bound(self, file: str, node: ast.AST) -> tuple[str, ast.AST] | None:
        """The one expression a name stands for."""
        found = self.names.target(file, node) if isinstance(node, ast.Name) else None
        if found is None or found[0] == LIBRARY or not isinstance(found[1], ast.expr):
            return None
        return found[0], found[1]

    def _records(self, file: str, node: ast.AST, depth: int = 0) -> tuple[Model, list[Link]] | None:
        """A Django manager or query set: its model, and the steps after the manager."""
        root, links = unroll(node)
        if depth > 6:
            return None
        if (model := self._class(file, root)) is None and links and links[0][1] is None:
            for size in range(1, len(links)):  # `models.Order.objects`
                front = node
                for _ in range(len(links) - size):
                    front = _bare(front)
                    front = front.func.value if isinstance(front, ast.Call) else front.value  # type: ignore[attr-defined]
                if links[size - 1][1] is not None:
                    break
                if (model := self._class(file, front)) is not None:
                    links = links[size:]
                    break
        if model is not None:
            if model.orm != DJANGO or not links or links[0][1] is not None or not self._is_manager(model, links[0][0]):
                return None
            return model, links[1:]
        bound = self._bound(file, root)
        inner = self._records(*bound, depth + 1) if bound else None
        if inner is None or not inner[1] or inner[1][-1][0] in _ONE | {"[]", "count", "exists", "aggregate"} | _DJANGO_BOTH:
            return None
        return inner[0], [*inner[1], *links]

    def _is_manager(self, model: Model, name: str) -> bool:
        if name in ("_default_manager", "_base_manager"):
            return True
        for file, cls in self.names.line(model.file, model.node):
            for given in self.names.own(cls, name):
                if not isinstance(given, ast.Call):
                    return False
                if isinstance(given.func, ast.Attribute) and given.func.attr == "as_manager":
                    return True
                made = self.names.target(file, given.func)
                if made is not None and made[0] == LIBRARY:
                    return str(made[1]).endswith("Manager")
                return made is not None and isinstance(made[1], ast.ClassDef) and any(
                    self.names.library(f, b).endswith(("Manager", "QuerySet")) or isinstance(b, ast.Call)
                    for f, c in self.names.line(made[0], made[1]) for b in c.bases)
        return name == "objects"

    def _instance(self, file: str, node: ast.AST, depth: int = 0) -> Model | None:
        """The model of one record, when the code says it."""
        node = _bare(node)
        if depth > 6:
            return None
        if isinstance(node, ast.Name) and node.id == "self":
            module = self.names.modules[file]
            cls = module.class_of(module.scope_of[node])
            return self.models.of_class(file, cls) if cls is not None else None
        if isinstance(node, ast.Call):
            if (model := self._class(file, node.func)) is not None:
                return model
            if self.names.library(file, node.func) == "django.shortcuts.get_object_or_404" and node.args:
                found = self._records(file, node.args[0])
                return self._class(file, node.args[0]) or (found[0] if found else None)
        if (found := self._records(file, node)) is not None:
            return found[0] if found[1] and found[1][-1][0] in _ONE | {"[]"} else None
        root, links = unroll(node)
        if links and links[-1][0] in _SQLALCHEMY_ONE:
            for name, call in links:
                if call is None or not call.args:
                    continue
                if name in ("query", "get") and len(call.args) == (1 if name == "query" else len(call.args)):
                    return self._class(file, call.args[0])
                inner, _ = unroll(call.args[0])
                if name in ("scalars", "scalar") and isinstance(inner, ast.Call) and len(inner.args) == 1 \
                        and self._statement(file, inner) == "select":
                    return self._class(file, inner.args[0])
        if isinstance(node, ast.Name):
            held = self.names.target(file, node)
            if held is not None and isinstance(held[1], _Param):
                kind = held[1].node.annotation
                return self._class(file, kind) if kind is not None else None
            if (bound := self._bound(file, node)) is not None:
                return self._instance(*bound, depth + 1)
        return None

    # Django

    def _alias(self, file: str, links: list[Link]) -> str | None:
        """Connection chosen by `.using(..)`: "" for the usual one, None when it is computed."""
        for name, call in reversed(links):
            if name in ("using", "db_manager") and call is not None:
                text = self.names.text_of(file, call.args[0]) if call.args else None
                return f"db:{text}" if text else None
        return ""

    def _django_chain(self, around: _Around, node: ast.AST) -> bool:
        found = self._records(around.file, node)
        if found is None:
            return False
        model, links = found
        if not links:
            return False
        names = [n for n, _ in links]
        own = next((n for n in names if n not in _DJANGO_KNOWN and (n[0] != "a" or n[1:] not in _DJANGO_KNOWN)), "")
        done = [n[1:] if n[0] == "a" and n[1:] in _DJANGO_KNOWN else n for n in names]
        rel = WRITE if set(done) & (_DJANGO_WRITES | _DJANGO_BOTH) else READ
        if own and done[-1] != own and any(n in _ONE for n in done[: done.index(own)]):
            own = ""
        if own:
            self._unsure(around, node, rel, f"{model.node.name}.objects.{own}")
            return True
        base = self._alias(around.file, links)
        if base is None:
            self._unsure(around, node, rel, f"{model.node.name} on a connection from a variable")
            return True
        for name, call in ((n, c) for n, (_, c) in zip(done, links) if n in _DJANGO_EFFECTS):
            word = name + (_marked(call) if name == "update" else "")
            for kind, why in self._django_effects(model, name, call):
                self._emit(around, node, kind, model, base, word, why)
        if rel == READ or set(done) & _DJANGO_BOTH:
            self._emit(around, node, READ, model, base)
        named = {k.arg for n, c in links if n in ("annotate", "alias") and c is not None for k in c.keywords}
        for name, call in links:
            if call is not None:
                self._lookups(around, node, model, name, call, named, base)
        return True

    def _django_effects(self, model: Model, name: str, call: ast.Call | None) -> list[tuple[str, str]]:
        """(relation, why it is only `writes`) of one step of a query set."""
        if name == "delete" and (why := self.models.own_delete(model, by_query=True)):
            return [(WRITE, why)]
        more = name == "bulk_create" and call is not None and any(
            k.arg == "update_conflicts" and not (isinstance(k.value, ast.Constant) and not k.value.value) for k in call.keywords)
        return [(rel, "") for rel in (*_DJANGO_EFFECTS[name], *([UPDATE] if more else []))]

    def _lookups(self, around: _Around, node: ast.AST, model: Model, name: str, call: ast.Call, named: set[str | None], base: str) -> None:
        """Tables behind `filter(author__name=..)` and `select_related("author")`."""
        paths: list[tuple[str, bool]] = []
        computed = False
        if name in ("filter", "exclude", "get", "get_or_create", "update_or_create"):
            computed = any(k.arg is None for k in call.keywords)
            paths += [(k.arg, False) for k in call.keywords if k.arg and k.arg != "defaults"]
        if name in _LOOKUP_NAMES:
            for one in call.args:
                text = self.names.text_of(around.file, one)
                if text is not None:
                    paths.append((text.lstrip("-"), name in _LOADS))
                elif not (isinstance(one, ast.Call) and self.names.library(around.file, one.func).startswith("django.db.models.")):
                    computed = True
        for one in [*call.args, *[k.value for k in call.keywords]]:
            for part in ast.walk(one):
                if isinstance(part, ast.Call) and self.names.library(around.file, part.func).startswith("django.db.models."):
                    last = self.names.library(around.file, part.func).rpartition(".")[2]
                    if last == "Q":
                        paths += [(k.arg, False) for k in part.keywords if k.arg]
                    elif last not in ("Value", "OuterRef"):
                        paths += [(a.value, last == "Prefetch") for a in part.args[:1] if isinstance(a, ast.Constant) and isinstance(a.value, str)]
        if computed:
            self._unsure(around, node, READ, f"{model.node.name}: {name} with names from a variable")
        for path, loads in dict.fromkeys(paths):
            if path.split("__")[0] not in named:
                self._path(around, node, model, path.split("__"), loads, base)

    def _path(self, around: _Around, node: ast.AST, model: Model, parts: list[str], loads: bool, base: str) -> None:
        for index, part in enumerate(parts):
            rest = parts[index + 1 :]
            relation: Relation | None = self.models.relation(model, part)
            forward = relation is not None and not relation.many
            if relation is None and not self.models.has_field(model, part) and part not in _LOOKUPS:
                relation = self.models.reverse(model, part)
                if relation is None and (loads or rest) and not part.endswith("_id"):
                    self._unsure(around, node, READ, f"{model.node.name}: {part}")
                    return
            if relation is None:
                return
            if forward and not loads and (not rest or rest[0] in _LOOKUPS):
                return  # the key is in the table itself
            if relation.unsure or relation.related is None:
                self._unsure(around, node, READ, relation.unsure or part)
                return
            if relation.through is not None:
                owner = relation.related if self.models.relation(model, part) is None else model
                where = NamedAt(owner.file, owner.node.lineno, owner.node.lineno, f"{owner.node.name}.{part}" if relation.by_default else "")
                self.use.accesses.append(Access(self._spot(around, node), READ, relation.through, base or model.base, where))
                if not loads and (not rest or rest[0] in _LOOKUPS):
                    return
            self._emit(around, node, READ, relation.related, base)
            model = relation.related

    def _django_other(self, around: _Around, node: ast.Call) -> bool:
        file = around.file
        if self.names.library(file, node.func) in ("django.shortcuts.get_object_or_404", "django.shortcuts.get_list_or_404") and node.args:
            model = self._class(file, node.args[0])
            if model is not None:
                self._emit(around, node, READ, model)
                self._lookups(around, node, model, "get", node, set(), "")
            elif self._records(file, node.args[0]) is None:
                self._unsure(around, node, READ, "get_object_or_404 with a model from a variable")
            return True
        if not isinstance(node.func, ast.Attribute) or DJANGO not in self.every_driver:
            return False
        name = node.func.attr
        if name not in ("save", "delete", "refresh_from_db", "asave", "adelete"):
            return False
        holder = node.func.value
        if isinstance(holder, ast.Call) and isinstance(holder.func, ast.Name) and holder.func.id == "super":
            module = self.names.modules[file]
            cls = module.class_of(module.scope_of[node])
            model = self.models.of_class(file, cls) if cls is not None else None
        else:
            model = self._instance(file, holder)
        rel, why, marked = READ if name == "refresh_from_db" else WRITE, "", ""
        given = {k.arg for k in node.keywords if not (isinstance(k.value, ast.Constant) and not k.value.value)}
        if name in ("save", "asave") and given & {"force_insert", "force_update", "update_fields"}:
            rel = CREATE if "force_insert" in given else UPDATE
            listed = next((k.value for k in node.keywords if k.arg == "update_fields"), None)
            if isinstance(listed, (ast.List, ast.Tuple, ast.Set)):
                marked = mark((str(e.value), None) for e in listed.elts if isinstance(e, ast.Constant))
        elif name in ("delete", "adelete") and model is not None:
            in_super = isinstance(holder, ast.Call) and isinstance(holder.func, ast.Name) and holder.func.id == "super"
            why = self.models.own_delete(model, above=in_super)
            rel = WRITE if why else DELETE
        if model is not None and model.orm == DJANGO:
            if any(k.arg == "using" for k in node.keywords):
                self._unsure(around, node, rel, f"{model.node.name} on a chosen connection")
            else:
                self._emit(around, node, rel, model, word="" if rel == READ else name.removeprefix("a") + marked, why=why)
            return True
        if model is None and self._knows_models(file):
            self._unsure(around, node, rel, f"{ast.unparse(holder)[:60] if isinstance(holder, (ast.Name, ast.Attribute)) else 'an object'}.{name}()")
            return True
        return False

    def _knows_models(self, file: str) -> bool:
        """The file defines Django models or imports from a file that does."""
        if file not in self.model_users:
            holders = {m.file for m in self.models.all if m.orm == DJANGO}
            near = {file}
            for node in self.names.modules[file].scope_of:
                if isinstance(node, ast.ImportFrom):
                    module = "." * node.level + (node.module or "")
                    dots = module + ("" if module.endswith(".") else ".")
                    near |= {self.names.file_of(file, m) or "" for m in (module, *[dots + a.name for a in node.names])}
            # `from .models import Order`, where models/__init__.py only passes it on
            folders = {f.rpartition("/")[0] for f in near if f.endswith("/__init__.py")}
            self.model_users[file] = bool(holders & near) or any(h.rpartition("/")[0] in folders for h in holders)
        return self.model_users[file]

    # SQLAlchemy

    def _statement(self, file: str, call: ast.Call) -> str:
        """`select`, `insert`, `update` or `delete` of SQLAlchemy; "" for any other call."""
        dotted = self.names.library(file, call.func)
        last = dotted.rpartition(".")[2]
        return last if dotted.startswith("sqlalchemy.") and last in _STATEMENTS else ""

    def _entity(self, file: str, node: ast.AST, depth: int = 0) -> Model | None:
        """The model or table behind `Order`, `Order.id`, `orders.c.id` or `aliased(Order)`."""
        node = _bare(node)
        if depth > 8:
            return None
        if isinstance(node, (ast.Name, ast.Attribute)):
            model = self._class(file, node)
            if model is not None:
                return model if model.orm == SQLALCHEMY else None
            if (table := self.models.table_object(file, node)) is not None:
                return table
            if isinstance(node, ast.Attribute):
                return self._entity(file, node.value, depth + 1)
            bound = self._bound(file, node)
            return self._entity(*bound, depth + 1) if bound else None
        if isinstance(node, ast.Call) and self.names.library(file, node.func) in ("sqlalchemy.orm.aliased", "sqlalchemy.alias") and node.args:
            return self._entity(file, node.args[0], depth + 1)
        return None

    def _mapped_relation(self, model: Model, name: str) -> tuple[bool, list[Model] | None]:
        """(the attribute is a relationship, the models it leads to)."""
        target: ast.expr
        for file, cls in self.names.line(model.file, model.node):
            for part in cls.body:
                if isinstance(part, ast.AnnAssign):
                    target, value = part.target, part.value
                elif isinstance(part, ast.Assign):
                    target, value = part.targets[0], part.value
                else:
                    continue
                if not isinstance(target, ast.Name) or target.id != name:
                    continue
                if not isinstance(value, ast.Call):
                    return False, None
                dotted = self.names.library(file, value.func)
                flask = isinstance(value.func, ast.Attribute) and self.models.made_by(file, value.func.value).startswith("flask_sqlalchemy")
                if not (dotted.startswith("sqlalchemy.") or flask) or not (dotted or value.func.attr).endswith("relationship"):  # type: ignore[attr-defined]
                    return False, None
                given = value.args[0] if value.args else next((k.value for k in value.keywords if k.arg == "argument"), None)
                if isinstance(given, ast.Lambda):
                    given = given.body
                if given is None and isinstance(part, ast.AnnAssign):
                    given = part.annotation
                    while isinstance(given, ast.Subscript):  # Mapped[list["Item"]]
                        given = given.slice
                text = self.names.text_of(file, given) if given is not None else None
                literal = isinstance(given, ast.Constant) and text
                related = self.models.named(str(text).rpartition(".")[2]) if literal else self._class(file, given) if given is not None else None
                if related is None:
                    return True, None
                between = next((k.value for k in value.keywords if k.arg == "secondary"), None)
                if between is None:
                    return True, [related]
                table = self.models.table_object(file, between)
                return True, [related, table] if table is not None else None
        return False, None

    def _entities(self, around: _Around, node: ast.AST, call: ast.Call, name: str) -> tuple[list[Model], bool]:
        """The models the arguments of a call name, and whether every plain argument is understood."""
        file, found, whole = around.file, [], True
        loose = name in _RELATION_USERS
        for one in [*call.args, *[k.value for k in call.keywords]]:
            nested: set[int] = set()
            for part in ast.walk(one):
                if id(part) in nested:
                    continue
                if isinstance(part, (ast.Name, ast.Attribute)):
                    nested |= {id(n) for n in ast.walk(part)}
                    model = self._entity(file, part)
                    if model is None:
                        continue
                    found.append(model)
                    holder = part.value if isinstance(part, ast.Attribute) else None
                    if holder is not None and model.node.name != "Table" and self._class(file, holder) is model:
                        is_relation, related = self._mapped_relation(model, part.attr)  # type: ignore[union-attr]
                        if related:
                            found += related
                        elif is_relation or loose and not self.names.own(model.node, part.attr):  # type: ignore[union-attr]
                            self._unsure(around, node, READ, f"{model.node.name}.{part.attr}")  # type: ignore[union-attr]
            if name in ("select", "query", *_RELATION_USERS) and isinstance(one, (ast.Name, ast.Starred)) and self._entity(file, one) is None:
                whole = whole and self._is_statement(file, one)
        return found, whole

    def _sqlalchemy(self, around: _Around, node: ast.Call) -> None:
        if SQLALCHEMY not in self.every_driver:
            return
        file = around.file
        root, links = unroll(node)
        steps = [(n, c) for n, c in links if c is not None]
        kind, first, target = "", None, None
        if isinstance(root, ast.Call):
            kind, first = self._statement(file, root), root
        elif steps:
            head = steps[0][1]
            if (statement := self._statement(file, head)):  # `sa.select(..)`
                kind, first, steps = statement, head, steps[1:]
            elif steps[0][0] in _STATEMENTS and (table := self.models.table_object(file, head.func.value)) is not None:  # type: ignore[attr-defined]
                kind, target, steps = steps[0][0], table, steps
        if kind:
            return self._read_statement(around, node, kind, first, target, steps)
        if links and links[0] == ("query", None) and (model := self._class(file, root)) is not None and model.orm == SQLALCHEMY:
            word = steps[-1][0] if steps and steps[-1][0] in ("delete", "update") else ""
            self._emit(around, node, _STATEMENTS.get(word, READ), model, word=word)
            return self._steps(around, node, steps, {id(model)})
        index = next((i for i, (n, _) in enumerate(steps) if n in ("query", "get", "scalar", *_SESSION_WRITES)), None)
        if index is None:
            return
        name, call = steps[index]
        session = self._is_session(file, call.func.value)  # type: ignore[attr-defined]
        if name == "query" and call.args:
            found, whole = self._entities(around, node, call, name)
            if not found and not session:
                return
            word = steps[-1][0] if steps[-1][0] in ("delete", "update") else ""
            rel = _STATEMENTS.get(word, READ)
            if found:
                self._emit(around, node, rel, found[0], word=word + (_marked(steps[-1][1]) if word == "update" else ""))
            for other in found[1:]:
                self._emit(around, node, READ, other)
            if not whole or not found:
                self._unsure(around, node, rel, "query of a model from a variable")
            self._steps(around, node, steps[index + 1 :], {id(m) for m in found})
        elif name == "get" and call.args:
            model = self._class(file, call.args[0])
            if model is not None and model.orm == SQLALCHEMY:
                self._emit(around, node, READ, model)
            elif session:
                self._unsure(around, node, READ, "get of a model from a variable")
        elif name in _SESSION_WRITES and call.args:
            self._session_write(around, node, name, call, session)

    def _read_statement(
        self, around: _Around, node: ast.Call, kind: str, first: ast.Call | None, target: Model | None, steps: list[tuple[str, ast.Call]]
    ) -> None:
        rel, word = _STATEMENTS[kind], "" if kind == "select" else kind
        if kind == "update":
            word += next(filter(None, (_marked(call) for name, call in steps if name in ("values", "ordered_values"))), "")
        both = next((n for n, _ in steps if n in _INSERT_OR_UPDATE), "") if kind == "insert" else ""
        seen: set[int] = set()
        if target is not None:
            self._emit(around, node, rel, target, word=both or word)
            seen.add(id(target))
        elif first is not None and kind != "select":
            made = self._entity(around.file, first.args[0]) if first.args else None
            if made is None:
                self._unsure(around, node, rel, f"{kind} of a table from a variable")
            else:
                self._emit(around, node, rel, made, word=both or word)
                seen.add(id(made))
        elif first is not None:
            steps = [("select", first), *steps]
        if both and (changed := target or (self._entity(around.file, first.args[0]) if first is not None and first.args else None)):
            self._emit(around, node, UPDATE, changed, word=both)
        self._steps(around, node, steps, seen)

    def _steps(self, around: _Around, node: ast.AST, steps: list[tuple[str, ast.Call]], seen: set[int]) -> None:
        """Every other model named in the steps of a statement is read."""
        for name, call in steps:
            found, whole = self._entities(around, node, call, name)
            for model in found:
                if id(model) not in seen:
                    seen.add(id(model))
                    self._emit(around, node, READ, model)
            if not whole:
                self._unsure(around, node, READ, f"{name} of a model from a variable")

    def _is_session(self, file: str, node: ast.AST, depth: int = 0) -> bool:
        node = _bare(node)
        if depth > 6:
            return False
        if isinstance(node, ast.Attribute) and node.attr == "session" and self.models.made_by(file, node.value) == "flask_sqlalchemy.SQLAlchemy":
            return True
        if isinstance(node, ast.Call):
            return self.names.library(file, node.func) in _SESSIONS or self._is_maker(file, node.func) or (
                isinstance(node.func, ast.Attribute) and node.func.attr == "begin" and self._is_session(file, node.func.value, depth + 1))
        if self._is_maker(file, node):
            return self.models.made_by(file, node) == "sqlalchemy.orm.scoped_session"
        for bound in self.names.bound(file, node)[:1]:
            if isinstance(bound, _Param):
                return self._is_session_type(file, bound.node.annotation)
            if isinstance(bound, ast.expr):
                return self._is_session(file, bound, depth + 1)
        found = self.names.target(file, node)
        return found is not None and found[0] not in (LIBRARY, file) and isinstance(found[1], ast.expr) and self._is_session(
            found[0], found[1], depth + 1)

    def _is_maker(self, file: str, node: ast.AST) -> bool:
        return self.models.made_by(file, node) in _SESSION_MAKERS

    def _is_session_type(self, file: str, node: ast.AST | None, depth: int = 0) -> bool:
        if node is None or depth > 5:
            return False
        if isinstance(node, ast.Subscript) and self.names.library(file, node.value).endswith(".Annotated"):
            return self._is_session_type(file, node.slice.elts[0] if isinstance(node.slice, ast.Tuple) else None, depth + 1)
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return False
        if self.names.library(file, node) in _SESSIONS:
            return True
        found = self.names.target(file, node)
        return found is not None and found[0] != LIBRARY and isinstance(found[1], ast.expr) and self._is_session_type(*found, depth + 1)  # type: ignore[arg-type]

    def _session_write(self, around: _Around, node: ast.AST, name: str, call: ast.Call, session: bool) -> None:
        file, given = around.file, call.args[0]
        if name.startswith("bulk_") and name.endswith("mappings"):
            items: list[Model | None] = [self._class(file, given)]
        elif name in ("add_all", "bulk_save_objects"):
            parts = given.elts if isinstance(given, (ast.List, ast.Tuple)) else [given.elt] if isinstance(given, (ast.ListComp, ast.GeneratorExp)) else [None]
            items = [self._instance(file, p) if p is not None else None for p in parts]
        else:
            items = [self._instance(file, given)]
        for model in items:
            if model is not None and model.orm != SQLALCHEMY:
                continue
            if model is not None and session:
                self._emit(around, node, _SESSION_WRITES[name], model, word=name)
            elif model is not None:  # `add` of something that is not known to be a session
                self._unsure(around, node, WRITE, f"{model.node.name} given to {name}()")
            elif session:
                self._unsure(around, node, WRITE, f"{name}() of an object from a variable")

    def _changed(self, around: _Around, node: ast.Assign | ast.AugAssign) -> None:
        """`order.state = ..` is written when the session commits, if the object belongs to one."""
        if SQLALCHEMY not in self.every_driver:
            return
        for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
            if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id != "self":
                bound = self._bound(around.file, target.value)
                if bound is not None and isinstance(_bare(bound[1]), ast.Call) and self._class(bound[0], _bare(bound[1]).func) is not None:  # type: ignore[attr-defined]
                    continue  # a new object: `add` is what stores it
                model = self._instance(around.file, target.value)
                if model is not None and model.orm == SQLALCHEMY:
                    self._unsure(around, node, WRITE, f"{model.node.name}: a changed object, stored when its session commits")


