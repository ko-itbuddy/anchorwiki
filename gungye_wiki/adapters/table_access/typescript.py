"""Tables used by TypeScript and JavaScript code: SQL text, the Prisma client and TypeORM.

An object counts as a Prisma client or a TypeORM repository only when its declared type or the
expression that makes it says so; a call that only looks like one is a gap.
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass, field

from gungye_wiki.adapters.call_graph.sites import nameless_around
from gungye_wiki.adapters.route_map.express_routes import ExpressRouteReader
from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, grammar_version, lines, named, recover_ts, parse_loosely, required, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_calls import _FUNCTIONS, Ref, Symbol, _arguments, _string, _unwrap, configures_typescript, enclosing_function, grammar_of
from gungye_wiki.adapters.route_map.ts_packages import Linked
from gungye_wiki.adapters.table_access.handlers import VERSION as HANDLERS
from gungye_wiki.adapters.table_access.handlers import with_handlers
from gungye_wiki.adapters.table_access.prisma_schema import PrismaModel, PrismaSchema
from gungye_wiki.adapters.table_access.sql import VERSION as SQL_VERSION
from gungye_wiki.adapters.table_access.sql import hole, is_statement, looks_like_sql, may_do_more, only_holes, read_sql, rel_of
from gungye_wiki.adapters.table_access.sql_values import sql_at
from gungye_wiki.domain.db_schema import TableName
from gungye_wiki.domain.framework_names import typeorm_table
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.table_access import (
    CALL,
    CREATE,
    DEFAULT_BASE,
    DELETE,
    EITHER,
    READ,
    SOFT_DELETE,
    UPDATE,
    WRITE,
    Access,
    NamedAt,
    Spot,
    TableUse,
    Unsure,
    mark,
)

READS = {"npm": ("@prisma/client", "typeorm", "pg", "mysql", "@neondatabase/serverless", "@vercel/postgres")}  # the libraries it reads, as adapters/libraries/known.toml names them

_CODE = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
_DRIVERS = {
    "pg": "postgres", "postgres": "postgres", "pg-promise": "postgres", "@neondatabase/serverless": "postgres", "@vercel/postgres": "postgres",
    "mysql": "mysql", "mysql2": "mysql", "mysql2/promise": "mysql", "mariadb": "mysql",
    "better-sqlite3": "sqlite", "sqlite3": "sqlite", "sqlite": "sqlite", "node:sqlite": "sqlite",
    "typeorm": "typeorm", "@nestjs/typeorm": "typeorm", "@prisma/client": "prisma",
}
_ORMS = frozenset({"typeorm", "prisma"})
_RUNS = frozenset("query execute prepare exec run all get each raw unsafe $queryRawUnsafe $executeRawUnsafe any many one none oneOrNone manyOrNone".split())
_TAGS = frozenset({"sql", "$queryRaw", "$executeRaw"})
_CLASSES = ("class_declaration", "abstract_class_declaration", "class")
_GLOBALS = ("globalThis", "global")
# Around a call, between it and its `await`.
_AROUND = ("parenthesized_expression", "as_expression", "satisfies_expression", "non_null_expression")
# What a function of the source can give back; a query builder or runner also carries the steps made so far.
_GIVEN_BACK = frozenset({"client", "source", "manager", "repo"})

_PRISMA_READS = frozenset("findUnique findUniqueOrThrow findFirst findFirstOrThrow findMany count aggregate groupBy".split())
_PRISMA_EFFECTS = {
    **dict.fromkeys("create createMany createManyAndReturn connectOrCreate".split(), (CREATE,)),
    **dict.fromkeys("update updateMany updateManyAndReturn".split(), (UPDATE,)),
    **dict.fromkeys("delete deleteMany".split(), (DELETE,)),
    "upsert": (CREATE, UPDATE),
}
_PRISMA_WRITES = frozenset(_PRISMA_EFFECTS) - {"connectOrCreate"}
_NESTED_WRITES = frozenset(_PRISMA_EFFECTS) - {"createManyAndReturn", "updateManyAndReturn"}
# What a step does to the table between two models that link to many of each other.
_BETWEEN = {
    **dict.fromkeys("create createMany connectOrCreate connect upsert".split(), (CREATE,)),
    **dict.fromkeys("disconnect delete deleteMany".split(), (DELETE,)),
    **dict.fromkeys("update updateMany".split(), (READ,)),
    "set": (CREATE, DELETE),
}
_LINKS = frozenset("connect disconnect set".split())

_REPO_READS = frozenset("""find findBy findOne findOneBy findOneOrFail findOneByOrFail findAndCount findAndCountBy count countBy exist
    exists existsBy sum average minimum maximum findByIds findOneById preload findTrees findRoots findDescendants findAncestors""".split())
# (relation, word). `delete` and `remove` always take the row out: only the soft ones look at `@DeleteDateColumn`.
_REPO_EFFECTS = {
    "save": ((WRITE, "save"),), "insert": ((CREATE, "insert"),), "upsert": ((CREATE, "upsert"), (UPDATE, "upsert")),
    **{n: ((UPDATE, n),) for n in "update increment decrement restore recover".split()},
    **{n: ((DELETE, n),) for n in "delete remove clear".split()},
    **{n: ((UPDATE, SOFT_DELETE),) for n in "softDelete softRemove".split()},
}
_REPO_WRITES = frozenset(_REPO_EFFECTS)
_REPO_NOTHING = frozenset("create merge hasId getId extend metadata target manager createQueryBuilder query".split())
_QB_WRITES = frozenset("insert update delete softDelete restore".split())
_QB_ENDS = frozenset("""getMany getOne getOneOrFail getRawMany getRawOne getRawAndEntities getManyAndCount getCount getExists
    execute stream""".split())
_QB_JOINS = frozenset(side + more for side in ("leftJoin", "innerJoin") for more in ("", "AndSelect", "AndMapOne", "AndMapMany"))
_RELATIONS = frozenset("OneToMany ManyToOne OneToOne ManyToMany".split())
Link = tuple[str, "Node | None"]


_WRITTEN = {"\\n": "\n", "\\t": "\t", "\\r": "\r"}  # what a string makes of these; others stay as written


def _written(part: Node) -> str:
    """One part of a string; a written line end or tab is that sign."""
    return _WRITTEN.get(text(part), text(part)) if part.type == "escape_sequence" else text(part)


@dataclass
class Entity:
    cls: Ref
    name: str
    table: TableName | None = None
    named: NamedAt | None = None
    why: str = ""


@dataclass
class Holds:
    """What an expression is: client | repo | manager | source | runner | builder."""

    kind: str
    entity: Entity | None = None
    links: list[Link] = field(default_factory=list)  # steps a query builder already has
    at: Ref | None = None


def _value(given: Node) -> str | None:
    """The value that a column is set to, as `mark` takes it."""
    if given.type in ("null", "true", "false", "number"):
        return text(given)
    if given.type == "string":
        return text(given)[1:-1]
    return CALL if given.type in ("call_expression", "new_expression") else None


def _configures(rel_path: str) -> bool:
    """The file says where an import leads; it holds no code."""
    return posixpath.basename(rel_path) == "package.json" or configures_typescript(rel_path)


def _awaited(call: Node) -> bool:
    if required(call, "function").type == "await_expression":  # `await a.b<T>()` parses with the `await` inside
        return True
    node = call.parent
    while node is not None and node.type in _AROUND:
        node = node.parent
    return node is not None and node.type == "await_expression"


def _returns(function: Node) -> list[tuple[Node, Node | None]]:
    """(statement, value) of each return that belongs to this function; an arrow with an expression is one."""
    body = required(function, "body")
    if body.type != "statement_block":
        return [(body, body)]
    found, stack = [], named(body)[::-1]
    while stack:
        node = stack.pop()
        if node.type == "return_statement":
            found.append((node, next(iter(named(node)), None)))
        elif node.type not in _FUNCTIONS and node.type not in _CLASSES:
            stack.extend(named(node)[::-1])
    return found


def _within(node: Node, outer: Node) -> bool:
    return outer.start_byte <= node.start_byte and node.end_byte <= outer.end_byte


def _guarded(assignment: Node, name: str) -> bool:
    """`if (!name) name = ..`, with nothing else to it."""
    statement = assignment.parent
    holder = statement.parent if statement is not None and statement.type == "expression_statement" else None
    if holder is not None and holder.type == "statement_block" and len(named(holder)) == 1:
        holder = holder.parent
    if holder is None or holder.type != "if_statement" or child(holder, "alternative") is not None:
        return False
    condition = _unwrap(child(holder, "condition"))
    return condition.type == "unary_expression" and text(child(condition, "operator")) == "!" \
        and text(child(condition, "argument")) == name


def unroll(node: Node) -> tuple[Node, list[Link]]:
    """`this.repo.find(x)` -> `this` and its steps: ("repo", None), ("find", call)."""
    links: list[Link] = []
    node = _unwrap(node)
    while True:
        function = _unwrap(child(node, "function")) if node.type == "call_expression" and child(node, "function") is not None else None
        if function is not None and function.type == "member_expression":
            links.append((text(child(function, "property")), node))
            node = _unwrap(child(function, "object"))
        elif node.type == "member_expression":
            links.append((text(child(node, "property")), None))
            node = _unwrap(child(node, "object"))
        else:
            return node, links[::-1]


def _is_site(node: Node) -> bool:
    """`prisma.order.findMany(..)`, `$queryRaw`, `getRepository(..)`, `db.query('SELECT ..')`, `@Entity(..)`"""
    if node.type == "property_identifier":
        return text(node).startswith(("$queryRaw", "$executeRaw"))
    function = child(node, "function") if node.type == "call_expression" else None
    if function is None:
        return False
    if function.type == "identifier":
        return text(function) == "getRepository" or text(function) == "Entity" and node.parent.type == "decorator"
    *_, before, _, name = ["", "", *(part.strip() for part in text(function).split("."))]
    first = text(_arguments(node)[0]).strip("`'\" \t\r\n").lower() if name == "query" and _arguments(node) else ""
    return function.type == "member_expression" and (
        before in ("prisma", "tx") or name == "getRepository" or first.startswith(("select", "insert", "update", "delete")))


class TypeScriptTableReader:
    name = "ts-tables"
    version = f"7+{grammar_version('tree-sitter-typescript')}+{SQL_VERSION}+{HANDLERS}"

    def language(self, rel_path: str) -> str | None:
        if rel_path.endswith(".prisma"):
            return "prisma"
        if _configures(rel_path):
            return "config"
        if rel_path.endswith((".d.ts", ".min.js")) or not rel_path.endswith(_CODE):
            return None
        return "typescript" if rel_path.endswith((".ts", ".tsx", ".mts", ".cts")) else "javascript"

    def count_sites(self, files: dict[str, str]) -> int:
        return sum(_is_site(node) for name, source in files.items() if not name.endswith(".prisma") and not _configures(name)
                   for node in walk(parse_loosely(grammar_of(name), source.encode("utf-8"))))

    def read(self, files: dict[str, str]) -> TableUse:
        use = TableUse()
        _Reader(files, use).run()
        use.accesses, use.unsure = list(dict.fromkeys(use.accesses)), list(dict.fromkeys(use.unsure))
        return with_handlers(use, files, ExpressRouteReader())


class _Reader:
    def __init__(self, files: dict[str, str], use: TableUse) -> None:
        self.use = use
        self.project = Linked(files)
        self.schema = PrismaSchema()
        databases = 0
        for name, source in one_by_one(sorted(files.items())):
            if name.endswith(".prisma"):
                databases += self.schema.add(name, source)
                use.files += 1
                continue
            if _configures(name):
                continue
            try:
                root, broken = recover_ts("typescript" if name.endswith((".ts", ".mts", ".cts")) else "tsx", source)
                self.project.load(name, root)
                use.broken.extend((name, start, end) for start, end in broken)
                use.files += 1
            except ParseFailed as error:
                use.unread[name] = f"parse_error: {error}"
        self.schema.finish()
        if databases > 1:
            self.schema.why = "the source has more than one Prisma database"
        self.used: set[tuple[str, int]] = set()  # literals that a known call runs
        self.drivers = {f: self._drivers(m.root.node) for f, m in self.project.modules.items()}
        self.every_driver = set().union(*self.drivers.values()) if self.drivers else set()
        self.prefixed = self.renamed = False
        # `$use` and `$extends` can turn a delete into an update.
        self.own_deletes = bool(self.schema.models) and any(
            node.type == "call_expression" and text(child(node, "function")).endswith((".$use", ".$extends")) and "delete" in text(node)
            for module in self.project.modules.values() for node in walk(module.root.node))
        if "typeorm" in self.every_driver:
            for module in self.project.modules.values():
                for node in walk(module.root.node):
                    if node.type == "pair" and text(child(node, "key")) in ("namingStrategy", "entityPrefix"):
                        self.renamed = True
                        self.prefixed = self.prefixed or text(child(node, "key")) == "entityPrefix"
        self._entities: dict[tuple, Entity | None] = {}
        self._lost: str | None = None  # where following a client stopped
        self._inside: set[tuple] = set()  # functions that are being read
        self._checking: set[str] = set()  # properties of `globalThis` that are being checked
        self._assigned: list[Ref] | None = None
        self._global_writes: dict[str, list[Ref]] | None = None
        self._calls: dict[tuple, list[Ref]] | None = None

    @staticmethod
    def _drivers(root: Node) -> set[str]:
        found = set()
        for node in walk(root):
            if node.type == "import_statement" and child(node, "source") is not None:
                found.add(_DRIVERS.get(_string(child(node, "source")), ""))
            elif node.type == "call_expression" and text(child(node, "function")) == "require" and _arguments(node):
                found.add(_DRIVERS.get(_string(_arguments(node)[0]), ""))
        return found - {""}

    def run(self) -> None:
        known = bool(self.every_driver or self.schema.models)
        nodes = [m.root.at(n) for m in self.project.modules.values() for n in walk(m.root.node)]
        for at in nodes:
            if at.node.type == "call_expression" and not self._sql(at) and known and not self._goes_on(at.node):
                self._call(at)
        for at in nodes:
            if at.node.type in ("string", "template_string") and (at.file, at.node.start_byte) not in self.used:
                body = "".join(text(c) if c.type != "template_substitution" else hole(i) for i, c in enumerate(at.node.named_children))
                if looks_like_sql(body) and (known or is_statement(body)):
                    self._unsure(at, rel_of(body), "SQL text that no known call runs")

    @staticmethod
    def _goes_on(node: Node) -> bool:
        """The call is the start of a longer chain, which is read as a whole."""
        parent = node.parent
        while parent is not None and parent.type in ("parenthesized_expression", "non_null_expression", "as_expression"):
            node, parent = parent, parent.parent
        if parent is None or parent.type != "member_expression" or child(parent, "object") != node:
            return False
        after = parent.parent
        # `repo.find().then(..)` and `(await repo.find()).length`: the chain ends before.
        return after is not None and after.type == "call_expression" and child(after, "function") == parent \
            and text(child(parent, "property")) not in ("then", "catch", "finally", "map", "filter", "forEach", "pipe")

    # results

    def _spot(self, at: Ref) -> Spot:
        name, where = enclosing_function(at)
        return Spot(at.file, name, "function", where if name else (1, 1), *lines(at.node), nameless=nameless_around(at.node))

    def _unsure(self, at: Ref, rel: str, raw: str) -> None:
        self.use.unsure.append(Unsure(self._spot(at), rel, raw))

    def _access(
        self, at: Ref, rel: str, table: TableName, where: NamedAt | None = None, base: str = DEFAULT_BASE, word: str = "", why: str = "",
    ) -> None:
        self.use.accesses.append(Access(self._spot(at), rel, table, base, where, word, why))

    def _emit(self, at: Ref, rel: str, entity: Entity, word: str = "") -> None:
        if entity.table is None:
            self._unsure(at, rel, entity.why or entity.name)
        else:
            self._access(at, rel, entity.table, entity.named, word=word)

    # SQL text

    def _text(self, at: Ref, seen: set[tuple[str, int]], depth: int = 0) -> str:
        """The text with a hole for each part that is no literal; `seen` gets the literals in it."""
        node = _unwrap(at.node)
        if depth > 8:
            return hole(0)
        if node.type == "string":
            seen.add((at.file, node.start_byte))
            return "".join(_written(c) for c in node.named_children if c.type in ("string_fragment", "escape_sequence"))
        if node.type == "template_string":
            seen.add((at.file, node.start_byte))
            return "".join(
                self._text(at.at(named(c)[0]), seen, depth + 1) if c.type == "template_substitution" and named(c) else _written(c)
                for c in node.named_children)
        if node.type == "number":
            return text(node)
        if node.type == "binary_expression" and text(child(node, "operator")) == "+":
            return self._text(at.at(child(node, "left")), seen, depth + 1) + self._text(at.at(child(node, "right")), seen, depth + 1)
        if node.type == "identifier":
            found = self.project.resolve(text(node), at.at(node))
            if found is not None and found.kind == "var" and found.ref is not None and not (
                    found.owner and self.project.assignments(found.owner, text(node))):
                return self._text(found.ref, seen, depth + 1)
        elif node.type == "member_expression":
            held = self.project.member(at.at(node))
            if held is not None and held[0] == "value":
                return self._text(held[1], seen, depth + 1)
        return hole(node.start_byte)

    def _sql(self, at: Ref) -> bool:
        function = child(at.node, "function")
        function = _unwrap(function) if function is not None else None
        given = child(at.node, "arguments")
        if function is None or given is None:
            return False
        name = text(child(function, "property")) if function.type == "member_expression" else text(function)
        if given.type == "template_string":  # sql`SELECT ..`
            if name not in _TAGS:
                return False
            body = given
        elif name in _RUNS and named(given):
            body = _unwrap(named(given)[0])
            if body.type == "object":  # { text: "SELECT ..", values: [..] }
                entries, _ = self.project.entries(at.at(body))
                holder = entries.get("text") or entries.get("sql")
                if holder is None:
                    return False
                at_body = holder
            else:
                at_body = at.at(body)
        else:
            return False
        at_body = at.at(body) if given.type == "template_string" else at_body
        seen: set[tuple[str, int]] = set()
        content = self._text(at_body, seen)
        if not looks_like_sql(content):
            if name in ("query", "execute", "$queryRawUnsafe", "$executeRawUnsafe") and (why := may_do_more(content)) \
                    and (not only_holes(content) or self._runs_sql(at, function) or self._may_run_sql(at, function, _unwrap(at_body.node))):
                self._unsure(at, {"$queryRawUnsafe": READ, "$executeRawUnsafe": WRITE}.get(name, EITHER), why)
                return True
            return False
        self.used |= seen
        base, why = DEFAULT_BASE, ""
        if not name.startswith("$") and len(self.every_driver) > 1:
            own = self.drivers[at.file] or self.every_driver
            if self._runs_orm(at, function):
                own = {"typeorm"}
            if len(own) > 1:
                why = "the source uses more than one database library"
            elif not own & _ORMS:
                base = f"db:{next(iter(own))}"
        found = read_sql(content)
        for rel, table, word in found.uses:
            if why:
                self._unsure(at, rel, why)
            else:
                self._access(at, rel, table, base=base, word=word)
        if not why:
            self.use.statements.append(sql_at(self._spot(at), base, content))
        if found.unsure:
            self._unsure(at, found.open_rel(content), found.unsure)
        return True

    def _runs_orm(self, at: Ref, function: Node) -> bool:
        return function.type == "member_expression" and self._holds(at.at(child(function, "object"))) is not None

    def _runs_sql(self, at: Ref, function: Node) -> bool:
        """The object is a connection as far as the code says; `router.query(x)` is none."""
        if function.type != "member_expression":
            return False
        if self._runs_orm(at, function):
            return True
        root = _unwrap(child(function, "object"))
        for _ in range(6):
            if root.type == "new_expression":
                return self._library(text(child(root, "constructor")), at)[0] in _DRIVERS
            if root.type == "call_expression":
                head, _ = unroll(root)
                return head.type == "identifier" and self._library(text(head), at)[0] in _DRIVERS
            if root.type != "identifier":
                return False
            found = self.project.resolve(text(root), at)
            if found is None or found.kind != "var" or found.ref is None:
                return found is not None and found.kind == "import" and found.source in _DRIVERS
            at, root = found.ref, _unwrap(found.ref.node)
        return False

    def _may_run_sql(self, at: Ref, function: Node, given: Node) -> bool:
        """Nothing in the code says that the object is no connection: `pool: any`, or a field whose type is not from another library."""
        if function.type != "member_expression" or given.type in ("new_expression", "object", "array", "arrow_function", "function_expression"):
            return False
        holder = _unwrap(child(function, "object"))
        if holder.type == "identifier":
            found = self.project.resolve(text(holder), at)
            if found is not None and found.kind == "var" and found.ref is not None:
                head, _ = unroll(_unwrap(found.ref.node))
                return not (head.type == "identifier" and self._library(text(head), at)[0])
            return found is None or found.kind != "import"
        if holder.type != "member_expression" or text(child(holder, "object")) != "this":
            return False
        name = text(child(holder, "property"))
        for node in walk(self.project.modules[at.file].root.node):
            if node.type in ("required_parameter", "optional_parameter", "public_field_definition") and (kind := child(node, "type")) is not None \
                    and text(child(node, "pattern") or child(node, "name")) == name:
                source = self._library(text(named(kind)[0]).partition("<")[0], at)[0] if named(kind) else ""
                return not source or source.startswith(".") or source in _DRIVERS
        return True

    # names and types

    def _library(self, name: str, at: Ref) -> tuple[str, str]:
        """(package, name in it) of an imported name; ("", "") for anything else."""
        front, _, last = name.partition(".")
        found = self.project.resolve(front, at)
        if found is None or found.kind != "import":
            return "", ""
        return found.source, last if found.name == "*" and last else found.name + (f".{last}" if last else "")

    def _type(self, at: Ref | None, depth: int = 0) -> Holds | None:
        """What a written type stands for."""
        if at is None or depth > 6:
            return None
        node = at.node
        if node.type in ("type_annotation", "parenthesized_type", "readonly_type") and named(node):
            return self._type(at.at(named(node)[0]), depth + 1)
        given: list[Node] = []
        if node.type == "generic_type":
            holder = child(node, "type_arguments") or next((c for c in named(node) if c.type == "type_arguments"), None)
            given = named(holder) if holder is not None else []
            node = child(node, "name") or named(node)[0]
        if node.type not in ("type_identifier", "nested_type_identifier", "identifier", "member_expression"):
            return None
        source, name = self._library(text(node), at.at(node))
        if source:
            return self._known(source, name, at, given)
        cls = self.project.class_named(text(node), at.at(node))
        return self._class_holds(cls, depth + 1) if cls is not None else None

    def _known(self, source: str, name: str, at: Ref, given: list[Node]) -> Holds | None:
        last = name.rpartition(".")[2]
        if source == "typeorm":
            if last in ("Repository", "TreeRepository"):
                return Holds("repo", self._entity_named(at.at(given[0])) if given else None)
            kind = {"EntityManager": "manager", "DataSource": "source", "Connection": "source", "QueryRunner": "runner",
                    "SelectQueryBuilder": "builder"}.get(last)
            return Holds(kind, self._entity_named(at.at(given[0])) if given else None) if kind else None
        # The generated client may be imported from any folder; its name is what Prisma fixes.
        if self.schema.models and (last == "PrismaClient" or name == "Prisma.TransactionClient"):
            return Holds("client")
        return None

    def _parent(self, cls: Ref) -> tuple[Ref, list[Node]] | None:
        """The class name after `extends`, and its type arguments."""
        heritage = next((c for c in cls.node.named_children if c.type == "class_heritage"), None)
        clause = next((c for c in heritage.named_children if c.type == "extends_clause"), None) if heritage is not None else None
        if clause is None:
            return None
        value = child(clause, "value") or named(clause)[0]
        holder = child(clause, "type_arguments") or next((c for c in named(clause) if c.type == "type_arguments"), None)
        return cls.at(value), named(holder) if holder is not None else []

    def _class_holds(self, cls: Ref, depth: int = 0) -> Holds | None:
        parent = self._parent(cls)
        if parent is None or depth > 6:
            return None
        source, name = self._library(text(parent[0].node), parent[0])
        if source:
            return self._known(source, name, parent[0], parent[1])
        above = self.project.class_named(text(parent[0].node), parent[0])
        return self._class_holds(above, depth + 1) if above is not None else None

    def _holds(self, at: Ref, depth: int = 0) -> Holds | None:
        """What an expression is, by its declared type or by what makes it."""
        found = self._held(at, depth)
        if found is None:
            self._stop(at)
        return found

    def _stop(self, at: Ref, imported: str = "") -> None:
        """The place where following stopped; the innermost one is set first and stays."""
        if self._lost is None:
            self._lost = f"{at.file}:{lines(at.node)[0]}" + (f" (import of {imported})" if imported else "")

    def _held(self, at: Ref, depth: int) -> Holds | None:
        node = _unwrap(at.node)
        at = at.at(node)
        if depth > 10:
            return None
        if node.type == "this":
            cls = self.project.enclosing_class(at)
            return self._class_holds(cls) if cls is not None else None
        if node.type == "new_expression":
            return self._type(at.at(child(node, "constructor")))
        if node.type == "identifier":
            found = self.project.resolve(text(node), at)
            if found is not None and found.kind == "import":
                self._stop_at_import(found, text(node))
            if found is None or found.ref is None:
                return None
            if found.kind == "param":
                return self._type(found.ref.at(child(found.ref.node, "type")) if child(found.ref.node, "type") is not None else None) \
                    or self._callback(found.owner, depth)
            if found.kind != "var":
                return None
            if found.owner and (assigned := self.project.assignments(found.owner, text(node))):
                self._stop(found.owner.at(assigned[0]))
                return None
            return self._holds(found.ref, depth + 1)
        if node.type == "call_expression":
            return self._made(at, depth)
        if node.type in ("binary_expression", "augmented_assignment_expression", "assignment_expression"):
            return self._either(at, depth)
        if node.type != "member_expression":
            return None
        name = text(child(node, "property"))
        saved = self._lost
        front = self._holds(at.at(child(node, "object")), depth + 1)
        self._lost = saved  # a member can be followed although its object is nothing known
        if front is not None:
            if name == "manager" and front.kind in ("source", "runner", "repo"):
                return Holds("manager")
            if _unwrap(child(node, "object")).type != "this":
                return None
        held = self.project.member(at)
        if held is None:
            return None
        if held[0] == "type":
            kind = child(held[1].node, "type")
            return self._type(held[1].at(kind)) if kind is not None else None
        return self._holds(held[1], depth + 1) if held[0] == "value" else None

    def _callback(self, function: Ref | None, depth: int) -> Holds | None:
        """The parameter of `client.$transaction(async (tx) => ..)`."""
        holder = function.node.parent if function is not None else None
        call = holder.parent if holder is not None and holder.type == "arguments" else None
        if call is None or call.type != "call_expression":
            return None
        callee = _unwrap(child(call, "function"))
        if callee.type != "member_expression" or text(child(callee, "property")) not in ("$transaction", "transaction"):
            return None
        front = self._holds(function.at(child(callee, "object")), depth + 1)  # type: ignore[union-attr]
        if front is None:
            return None
        return Holds("client") if front.kind == "client" else Holds("manager") if front.kind in ("source", "manager") else None

    def _made(self, at: Ref, depth: int) -> Holds | None:
        """What a call returns."""
        function, args = _unwrap(child(at.node, "function")), _arguments(at.node)
        if function.type == "identifier":
            if self._library(text(function), at) == ("typeorm", "getRepository") and args:
                return Holds("repo", self._entity_named(at.at(args[0])))
            if self._library(text(function), at) == ("typeorm", "getManager"):
                return Holds("manager")
            return self._returned(at, at.at(function), depth)
        if function.type != "member_expression":
            return None
        name = text(child(function, "property"))
        saved = self._lost
        front = self._holds(at.at(child(function, "object")), depth + 1)
        if front is None:
            entity = self._entity_named(at.at(child(function, "object")))
            if entity and name == "createQueryBuilder":
                return Holds("builder", entity, [(name, at.node)], at)
            self._lost = saved
            return self._returned(at, at.at(function), depth)
        if name == "$extends" and front.kind == "client" or name == "extend" and front.kind == "repo":
            return front
        if name in ("getRepository", "getTreeRepository", "withRepository") and args:
            return Holds("repo", self._entity_named(at.at(args[0])))
        if name == "createQueryRunner":
            return Holds("runner")
        if name == "createQueryBuilder":
            entity = front.entity if front.kind == "repo" else self._entity_named(at.at(args[0])) if args else None
            shifted = front.kind != "repo" and bool(args)
            return Holds("builder", entity, [("createQueryBuilder" if not shifted else "from", at.node)], at)
        if front.kind == "builder" and name not in _QB_ENDS:
            return Holds("builder", front.entity, [*front.links, (name, at.node)], front.at or at)
        return None

    # defaults: `left ?? right`, `left || right`

    def _either(self, at: Ref, depth: int) -> Holds | None:
        """A client or data source, when what stands on the left cannot be anything else."""
        node = at.node
        operator = "=" if node.type == "assignment_expression" else text(child(node, "operator"))
        if operator not in ("??", "||", "??=", "||=", "="):
            return None
        right = self._holds(at.at(child(node, "right")), depth + 1)
        if right is None or right.kind not in ("client", "source"):
            return None
        left = at.at(child(node, "left"))
        if (name := self._global_property(left)) is not None:
            return right if self._only(name, right.kind, depth + 1) else None
        if operator not in ("??", "||"):
            return None
        declared = self._declared(left)
        return right if declared is not None and declared.kind == right.kind else None

    def _declared(self, at: Ref) -> Holds | None:
        """What the written type of a name or member says; `undefined` and `null` beside it are left aside."""
        node = _unwrap(at.node)
        holder: Ref | None = None
        if node.type == "identifier":
            found = self.project.resolve(text(node), at.at(node))
            if found is not None and found.ref is not None and found.kind in ("param", "var"):
                holder = found.ref if found.kind == "param" else found.ref.at(found.ref.node.parent)
        elif node.type == "member_expression":
            held = self.project.member(at.at(node))
            holder = held[1] if held is not None and held[0] == "type" else None
        annotation = child(holder.node, "type") if holder is not None else None
        if annotation is None:
            return None
        parts, stack = [], named(annotation)[:1]
        while stack:
            part = stack.pop()
            if part.type == "union_type":
                stack.extend(named(part))
            elif text(part) not in ("null", "undefined"):
                parts.append(part)
        return self._type(holder.at(parts[0])) if len(parts) == 1 else None  # type: ignore[union-attr]

    def _is_global(self, at: Ref, depth: int = 0) -> bool:
        """`globalThis`, `global`, or a variable that stands for one of them."""
        node = _unwrap(at.node)
        if node.type != "identifier" or depth > 3:
            return False
        found = self.project.resolve(text(node), at.at(node))
        if found is None:
            return text(node) in _GLOBALS
        return found.kind == "var" and found.ref is not None and self._is_global(found.ref, depth + 1) \
            and not (found.owner and self.project.assignments(found.owner, text(node)))

    def _global_property(self, at: Ref) -> str | None:
        node = _unwrap(at.node)
        if node.type == "member_expression":
            name = text(child(node, "property"))
        elif node.type == "subscript_expression" and required(node, "index").type == "string":
            name = _string(child(node, "index"))
        else:
            return None
        return name if self._is_global(at.at(child(node, "object"))) else None

    def _only(self, name: str, kind: str, depth: int, besides: Ref | None = None) -> bool:
        """Every value that the source gives to this global property is of this kind; `besides` is checked already."""
        if name in self._checking:  # `globalThis.prisma = prisma`, where `prisma` falls back to that property
            return True
        if self._global_writes is None:
            self._global_writes = {}
            for at in self._assignments():
                if (written := self._global_property(at.at(child(at.node, "left")))) is not None:
                    self._global_writes.setdefault(written, []).append(at)
        self._checking.add(name)
        try:
            for at in self._global_writes.get(name, []):
                if besides is not None and at.file == besides.file and _within(at.node, besides.node):
                    continue
                saved = self._lost
                held = self._holds(at.at(child(at.node, "right")), depth)
                self._lost = saved
                if held is None or held.kind != kind:
                    self._stop(at)
                    return False
            return True
        finally:
            self._checking.discard(name)

    def _assignments(self) -> list[Ref]:
        if self._assigned is None:
            self._assigned = [
                module.root.at(node) for module in self.project.modules.values() for node in walk(module.root.node)
                if node.type in ("assignment_expression", "augmented_assignment_expression")
            ]
        return self._assigned

    # functions of this source

    def _stop_at_import(self, symbol: Symbol, name: str) -> None:
        if (there := self.project.import_of(symbol)) is not None:
            self._stop(there[0].at(there[1]), name)

    def _function(self, callee: Ref) -> Ref | None:
        """The function of this source that a callee names, unless the name is given another one."""
        node = _unwrap(callee.node)
        function = self.project.function_of(callee)
        if function is None or node.type != "identifier":
            return function
        found = self.project.resolve(text(node), callee.at(node))
        holder = function.node.parent
        if found is not None and found.kind == "var" and found.owner:
            scope = found.owner
        elif holder is not None and holder.type == "variable_declarator" and holder.parent.children[0].type != "const":
            scope = self.project.modules[function.file].root
        else:
            return function
        return None if self.project.assignments(scope, text(node)) else function

    def _returned(self, call: Ref, callee: Ref, depth: int) -> Holds | None:
        """What a call of a function of this source gives."""
        if (function := self._function(callee)) is not None:
            return self._of_function(function, call, depth)
        head = _unwrap(callee.node)
        while head.type in ("member_expression", "subscript_expression", "call_expression"):
            head = _unwrap(child(head, "function" if head.type == "call_expression" else "object"))
        if head.type == "identifier":
            found = self.project.resolve(text(head), callee.at(head))
            if found is not None and found.kind == "import":
                self._stop_at_import(found, text(head))
        self._stop(call)
        return None

    def _of_function(self, function: Ref, call: Ref, depth: int) -> Holds | None:
        node = function.node
        if depth > 10 or function.ident in self._inside:
            return None
        if child(node, "body") is None or node.type.startswith("generator") or any(c.type == "*" for c in node.children):
            self._stop(function)
            return None
        if any(c.type == "async" for c in node.children) and not _awaited(call.node):
            self._stop(call)
            return None
        returns = _returns(node)
        self._inside.add(function.ident)
        try:
            if len(returns) == 1 and returns[0][1] is not None:
                taken, held = self._keeper(function, call, returns[0][1], depth)
                if taken:
                    return held
            return self._all_return(function, returns, depth)
        finally:
            self._inside.discard(function.ident)

    def _all_return(self, function: Ref, returns: list[tuple[Node, Node | None]], depth: int) -> Holds | None:
        result: Holds | None = None
        for statement, value in returns:
            held = self._holds(function.at(value), depth + 1) if value is not None else None
            same = held is not None and held.kind in _GIVEN_BACK and (result is None or (
                held.kind, held.entity and held.entity.cls.ident) == (result.kind, result.entity and result.entity.cls.ident))
            if not same:
                self._stop(function.at(statement))
                return None
            result = held
        if result is None:
            self._stop(function)
        return result

    def _keeper(self, function: Ref, call: Ref, returned: Node, depth: int) -> tuple[bool, Holds | None]:
        """A function that keeps what its argument makes: `keep("p", () => new PrismaClient())`.

        (False, None) when it is not written in one of the forms that give that value back.
        """
        params: dict[str, int] = {}
        for index, parameter in enumerate(self.project.parameters(function)):
            pattern = child(parameter, "pattern") or parameter
            if pattern.type == "assignment_pattern":
                pattern = child(pattern, "left")
            if pattern.type == "identifier":
                params[text(pattern)] = index
        form = self._form(function, _unwrap(returned), params) if params else None
        if form is None:
            return False, None
        kept, name = form
        given, index = _arguments(call.node), params[name]
        if index >= len(given) or any(a.type == "spread_element" for a in given[:index + 1]) \
                or self.project.assignments(function, name):
            return True, None
        if (made := self._function(call.at(given[index]))) is None:
            return True, self._returned(call, call.at(given[index]), depth)
        value = self._of_function(made, call, depth + 1)
        if value is None or kept is not None and not self._kept(function, call, kept, (index, made), value.kind, params, depth):
            return True, None
        return True, value

    def _form(self, function: Ref, returned: Node, params: dict[str, int]) -> tuple[Node | None, str] | None:
        """(where the value is kept, the parameter that makes it) of the forms of `_keeper`."""

        def makes(node: Node) -> str:
            node = _unwrap(node)
            if node.type != "call_expression" or _arguments(node):
                return ""
            callee = _unwrap(child(node, "function"))
            found = self.project.lookup(text(callee), function.at(callee)) if callee.type == "identifier" else None
            ours = found is not None and found.kind == "param" and found.scope.ident == function.ident
            return text(callee) if ours and text(callee) in params else ""

        def defaults(node: Node, operators: tuple[str, ...]) -> tuple[Node, str] | None:
            if node.type not in ("binary_expression", "augmented_assignment_expression") \
                    or text(child(node, "operator")) not in operators:
                return None
            name = makes(child(node, "right"))
            return (child(node, "left"), name) if name else None

        def writes(node: Node) -> list[Node]:
            return self.project.assignments(function, text(node))

        if name := makes(returned):
            return None, name
        if (found := defaults(returned, ("??", "||"))) is not None:
            return found if not writes(found[0]) else None
        if (found := defaults(returned, ("??=", "||="))) is not None:
            return found if writes(found[0]) == [returned] else None
        if returned.type == "identifier":
            symbol = self.project.lookup(text(returned), function.at(returned))
            value = symbol.ref.node if symbol is not None and symbol.kind == "var" and symbol.ref is not None else None
            if value is not None and _within(value, function.node) and value.parent.parent.children[0].type == "const" \
                    and (found := defaults(_unwrap(value), ("??", "||"))) is not None:
                stored = writes(found[0])
                if len(stored) == 1 and stored[0].type == "assignment_expression" \
                        and text(child(stored[0], "right")) == text(returned):
                    return found
        if returned.type not in ("identifier", "member_expression", "subscript_expression") or len(stored := writes(returned)) != 1:
            return None
        if (found := defaults(stored[0], ("??=", "||="))) is not None:
            return returned, found[1]
        if stored[0].type == "assignment_expression" and _guarded(stored[0], text(returned)) \
                and (name := makes(child(stored[0], "right"))):
            return returned, name
        return None

    def _kept(
        self, function: Ref, call: Ref, kept: Node, maker: tuple[int, Ref], kind: str, params: dict[str, int], depth: int,
    ) -> bool:
        """What is kept there before cannot be anything else than what the argument makes."""
        kept = _unwrap(kept)
        if kept.type not in ("identifier", "member_expression", "subscript_expression"):
            return False
        root = kept
        while root.type in ("member_expression", "subscript_expression"):
            root = _unwrap(child(root, "object"))
        keys: list[str] = []
        for node in walk(kept):
            if node.type != "identifier":
                continue
            found = self.project.lookup(text(node), function.at(node))
            if found is None:
                continue
            if found.kind == "param" and found.scope.ident == function.ident:
                if node == root:  # a caller can hand over anything: its type has to say what
                    declared = self._declared(function.at(kept))
                    return declared is not None and declared.kind == kind
                keys.append(text(node))
            elif found.kind == "var" and found.ref is not None and _within(found.ref.node, function.node) \
                    and any(n.type == "identifier" and text(n) in params for n in walk(found.ref.node)):
                return False
        given = _arguments(call.node)
        literals: dict[str, str] = {}
        for key in keys:
            index = params[key]
            if index >= len(given) or _unwrap(given[index]).type != "string":
                return False
            literals[key] = _string(_unwrap(given[index]))
        if literals and not self._one_maker(function, call, maker, {params[k]: v for k, v in literals.items()}):
            return False
        holder = child(kept, "object") if kept.type != "identifier" else None
        if holder is not None and self._is_global(function.at(holder)):
            if kept.type == "member_expression":
                name = text(child(kept, "property"))
            else:
                index_node = required(kept, "index")
                name = _string(index_node) if index_node.type == "string" else literals.get(text(index_node), "")
            return bool(name) and self._only(name, kind, depth + 1, besides=function)
        return self._filled_here_only(function, kept)

    def _filled_here_only(self, function: Ref, kept: Node) -> bool:
        """A variable of this source that starts empty and that nothing outside the function writes to."""
        root = kept
        while root.type in ("member_expression", "subscript_expression"):
            root = _unwrap(child(root, "object"))
        if root.type != "identifier":
            return False
        found = self.project.lookup(text(root), function.at(root))
        if found is None or found.kind != "var":
            return False
        value = _unwrap(found.ref.node) if found.ref is not None else None
        empty = value is None or value.type in ("null", "undefined")
        if kept.type == "identifier":
            whole = self.project.modules[function.file].root
            return empty and all(_within(n, function.node) for n in self.project.assignments(whole, text(kept)))
        if not (empty or value.type == "object" and not named(value)):  # type: ignore[union-attr]
            return False
        for at in self._assignments():
            if at.file == function.file and _within(at.node, function.node):
                continue
            left = _unwrap(child(at.node, "left"))
            if left.type not in ("member_expression", "subscript_expression"):
                continue
            while left.type in ("member_expression", "subscript_expression"):
                left = _unwrap(child(left, "object"))
            there = self.project.resolve(text(left), at.at(left)) if left.type == "identifier" else None
            if there is not None and there.ref is not None and found.ref is not None and there.ref.ident == found.ref.ident \
                    or at.file == function.file and text(left) == text(root):
                return False
        return True

    def _one_maker(self, function: Ref, call: Ref, maker: tuple[int, Ref], names: dict[int, str]) -> bool:
        """No other call of `function` may keep something else under the same names."""
        if self._calls is None:
            self._calls = {}
            for module in self.project.modules.values():
                for node in walk(module.root.node):
                    if node.type != "call_expression":
                        continue
                    callee = _unwrap(child(node, "function"))
                    if callee.type in ("identifier", "member_expression") \
                            and (target := self._function(module.root.at(callee))) is not None:
                        self._calls.setdefault(target.ident, []).append(module.root.at(node))
        for other in self._calls.get(function.ident, []):
            if other.ident == call.ident:
                continue
            given = _arguments(other.node)
            texts = {i: _string(_unwrap(given[i])) for i in names if i < len(given) and _unwrap(given[i]).type == "string"}
            if any(texts[i] != names[i] for i in texts):
                continue
            index, made = maker
            there = self._function(other.at(given[index])) if index < len(given) else None
            if there is None or there.ident != made.ident:
                self._stop(other)
                return False
        return True

    # TypeORM entities

    def _decorators(self, cls: Ref) -> list[Node]:
        holders = [cls.node, *([cls.node.parent] if cls.node.parent is not None and cls.node.parent.type == "export_statement" else [])]
        return [c for h in holders for c in h.named_children if c.type == "decorator"]

    def _decorated(self, at: Ref, decorators: list[Node], wanted: frozenset[str]) -> tuple[str, Node] | None:
        """(name, call) of the first of these TypeORM decorators."""
        for one in decorators:
            call = named(one)[0] if named(one) else None
            if call is not None and call.type == "call_expression":
                source, name = self._library(text(child(call, "function")), at)
                if source == "typeorm" and name in wanted:
                    return name, call
        return None

    def _entity_named(self, at: Ref) -> Entity | None:
        node = _unwrap(at.node)
        if node.type not in ("identifier", "type_identifier"):
            return None
        cls = self.project.class_named(text(node), at.at(node))
        return self._entity(cls) if cls is not None else None

    def _entity(self, cls: Ref) -> Entity | None:
        if cls.ident not in self._entities:
            self._entities[cls.ident] = None
            self._entities[cls.ident] = self._read_entity(cls)
        return self._entities[cls.ident]

    def _read_entity(self, cls: Ref) -> Entity | None:
        found = self._decorated(cls, self._decorators(cls), frozenset({"Entity", "ChildEntity", "ViewEntity"}))
        if found is None:
            return None
        label = child(cls.node, "name")
        entity = Entity(cls, text(label) if label is not None else "")
        if found[0] == "ViewEntity":
            entity.why = f"{entity.name} is a view"
            return entity
        if found[0] == "ChildEntity":
            parent = self._parent(cls)
            above = self._entity_named(parent[0]) if parent else None
            if above is None:
                entity.why = f"the parent of {entity.name} is not known"
            else:
                entity.table, entity.named, entity.why = above.table, above.named, above.why
            return entity
        name, schema, unknown = "", "", self.prefixed
        for given in _arguments(found[1]):
            literal = self.project.object_literal(cls.at(given))
            if literal is None:
                value = self._literal(cls.at(given))
                name, unknown = value or "", unknown or not value
                continue
            entries, spreads = self.project.entries(literal)
            unknown = unknown or bool(spreads) or "database" in entries
            for key in ("name", "schema"):
                if key in entries:
                    value = self._literal(entries[key])
                    unknown = unknown or not value
                    name, schema = (value or "", schema) if key == "name" else (name, value or "")
        if unknown or not name and self.renamed:
            entity.why = f"{entity.name} computes its table"
        elif "." in name:
            entity.why = f"{entity.name} has a name with a dot"
        else:
            first, last = lines(found[1])
            entity.table = TableName(schema, name or typeorm_table(entity.name))
            entity.named = NamedAt(cls.file, first, last if name or label is None else label.end_point.row + 1, "" if name else entity.name)
        return entity

    def _literal(self, at: Ref) -> str | None:
        content = self._text(at, set())
        return content if "anc_hole_" not in content else None

    def _relation(self, entity: Entity, name: str) -> tuple[Entity | None, tuple[TableName, NamedAt] | None, dict[str, Ref], str] | None:
        """(related entity, table between, options, why not certain) of a relation property."""
        body = child(entity.cls.node, "body")
        waiting: list[Node] = []
        for member in named(body):
            if member.type == "decorator":
                waiting.append(member)
                continue
            label = child(member, "name")
            if label is None or text(label) != name:
                waiting = []
                continue
            decorators = [*waiting, *[c for c in member.named_children if c.type == "decorator"]]
            found = self._decorated(entity.cls, decorators, _RELATIONS)
            if found is None:
                return None
            args = _arguments(found[1])
            target = _unwrap(args[0]) if args else None
            if target is not None and target.type == "arrow_function":
                target = _unwrap(child(target, "body"))
            related = self._entity_named(entity.cls.at(target)) if target is not None else None
            last = self.project.object_literal(entity.cls.at(args[-1])) if len(args) > 1 and _unwrap(args[-1]).type == "object" else None
            options = self.project.entries(last)[0] if last is not None else {}
            if related is None:
                return None, None, options, f"{entity.name}.{name}"
            if found[0] != "ManyToMany":
                return related, None, options, ""
            joined = self._decorated(entity.cls, decorators, frozenset({"JoinTable"}))
            if joined is None or entity.table is None or related.table is None:
                return related, None, options, f"{entity.name}.{name}"  # the other side names the table
            given = _arguments(joined[1])
            where = lines(joined[1])
            table = ""
            if given:
                literal = self.project.object_literal(entity.cls.at(given[0]))
                entries = self.project.entries(literal)[0] if literal is not None else {}
                if literal is None or "name" in entries:
                    table = (self._literal(entries["name"]) if literal is not None else self._literal(entity.cls.at(given[0]))) or ""
                    if not table:
                        return related, None, options, f"{entity.name}.{name}"
            if table:
                return related, (TableName(entity.table.schema, table), NamedAt(entity.cls.file, *where)), options, ""
            if self.renamed:
                return related, None, options, f"{entity.name}.{name}"
            made = typeorm_table(f"{entity.table.name}_{name}_{related.table.name}")
            return related, (TableName(entity.table.schema, made), NamedAt(entity.cls.file, *where, f"{entity.name}.{name}")), options, ""
        parent = self._parent(entity.cls)
        cls = self.project.class_named(text(parent[0].node), parent[0]) if parent else None
        if cls is None:
            return None
        found_above = self._relation(Entity(cls, entity.name, entity.table, entity.named), name) if cls.ident != entity.cls.ident else None
        return found_above

    def _relation_names(self, entity: Entity) -> list[str]:
        """Properties of the class itself with a relation decorator."""
        found = []
        for member in named(child(entity.cls.node, "body")):
            label = child(member, "name")
            if label is not None and member.type == "public_field_definition" and self._relation(entity, text(label)) is not None:
                found.append(text(label))
        return found

    def _follow(self, at: Ref, entity: Entity, path: list[str]) -> Entity | None:
        """Read the tables behind `items.product`; the entity at its end."""
        for name in path:
            found = self._relation(entity, name)
            if found is None or found[0] is None or found[3]:
                self._unsure(at, READ, f"{entity.name}.{name}")
                if found is None or found[0] is None:
                    return None
            if found[1] is not None:
                self._access(at, READ, *found[1])
            self._emit(at, READ, found[0])  # type: ignore[arg-type]
            entity = found[0]  # type: ignore[assignment]
        return entity

    # one chain

    def _call(self, at: Ref) -> None:
        root, links = unroll(at.node)
        if not links:
            return
        last, call = links[-1]
        if call is None:
            return
        if self._prisma(at, links, root):
            return
        if "typeorm" not in self.every_driver:
            return
        function = _unwrap(child(call, "function"))
        holder = at.at(child(function, "object"))
        whole = self._holds(at)
        if whole is not None and whole.kind == "builder":
            return self._builder(at, whole, ended=False)
        front = self._holds(holder)
        args = _arguments(call)
        if front is not None and front.kind == "builder":
            return self._builder(at, Holds("builder", front.entity, [*front.links, (last, call)], front.at), ended=True)
        if front is not None and front.kind == "repo":
            return self._repository(at, front.entity, last, args)
        entity = self._entity_named(holder)
        if entity is not None and last in _REPO_READS | _REPO_WRITES:  # `Order.findOneBy(..)`
            return self._repository(at, entity, last, args)
        if last not in _REPO_READS | _REPO_WRITES:
            return
        if front is not None and front.kind == "manager":
            first = self._entity_named(at.at(args[0])) if args else None
            if first is not None:
                return self._repository(at, first, last, args[1:])
            cls = self.project.instance_class(at.at(args[0])) if args else None
            entity = self._entity(cls) if cls is not None else None
            if entity is None:
                return self._unsure(at, READ if last in _REPO_READS else WRITE, f"{last}() of an entity from a variable")
            return self._repository(at, entity, last, args)
        if front is None and args and (entity := self._entity_named(at.at(args[0]))) is not None:
            return self._unsure(at, READ if last in _REPO_READS else WRITE, f"{last}({entity.name}) on an object of unknown type")
        if front is None and last in ("save", "remove", "softRemove", "recover") and not args:
            cls = self.project.instance_class(holder)
            entity = self._entity(cls) if cls is not None else None
            if entity is not None:
                self._repository(at, entity, last, [])

    def _repository(self, at: Ref, entity: Entity | None, name: str, args: list[Node]) -> None:
        if name in _REPO_NOTHING:
            return
        rel = READ if name in _REPO_READS else WRITE
        if name not in _REPO_READS | _REPO_WRITES:
            # A method of an own repository class is read where it is written.
            return
        if entity is None:
            return self._unsure(at, rel, f"{name}() of a repository without a known entity")
        marked = self._marked(at.at(args[1])) if name == "update" and len(args) > 1 else ""
        for kind, word in _REPO_EFFECTS.get(name, ((READ, ""),)):
            self._emit(at, kind, entity, word + marked)
        for relation in self._relation_names(entity):
            _, _, options, _ = self._relation(entity, relation) or (None, None, {}, "")
            if rel == READ and name.startswith("find") and "eager" in options and text(options["eager"].node) == "true":
                self._follow(at, entity, [relation])
            if name in ("save", "remove", "softRemove", "recover") and "cascade" in options and text(options["cascade"].node) != "false":
                self._unsure(at, WRITE, f"{entity.name}.{relation}: stored along with it")
        if rel == READ and args and name != "preload":
            self._find_options(at, entity, args[0], whole=not name.endswith(("By", "ByOrFail")))

    def _find_options(self, at: Ref, entity: Entity, given: Node, whole: bool) -> None:
        literal = self.project.object_literal(at.at(given))
        if literal is None:
            if _unwrap(given).type not in ("number", "string") and self._relation_names(entity):
                self._unsure(at, READ, f"{entity.name}: options from a variable")
            return
        entries, spreads = self.project.entries(literal)
        if spreads and self._relation_names(entity):
            self._unsure(at, READ, f"{entity.name}: options from a variable")
        if not whole:
            return self._tree(at, entity, literal)
        for key in ("relations", "where", "order", "select"):
            if key not in entries:
                continue
            value = _unwrap(entries[key].node)
            if value.type == "array" and key == "relations":
                for item in named(value):
                    path = self._literal(entries[key].at(item))
                    if path is None:
                        self._unsure(at, READ, f"{entity.name}: relations from a variable")
                    else:
                        self._follow(at, entity, path.split("."))
            else:
                for one in named(value) if value.type == "array" else [value]:
                    if (inner := self.project.object_literal(entries[key].at(one))) is not None:
                        self._tree(at, entity, inner)
                    elif self._relation_names(entity) and key != "select":
                        self._unsure(at, READ, f"{entity.name}: {key} from a variable")

    def _tree(self, at: Ref, entity: Entity, literal: Ref) -> None:
        """`{ customer: { name: "x" } }`: every key that is a relation joins its table."""
        entries, _ = self.project.entries(literal)
        for key, value in entries.items():
            if text(value.node) == "false" or self._relation(entity, key) is None:
                continue
            related = self._follow(at, entity, [key])
            inner = self.project.object_literal(value)
            if related is not None and inner is not None:
                self._tree(at, related, inner)

    def _builder(self, at: Ref, holds: Holds, ended: bool) -> None:
        """One chain of a query builder. Without an end (`getMany`) only its joins are certain."""
        names = [n for n, _ in holds.links]
        does = [effect for n in names if n in _QB_WRITES for effect in _REPO_EFFECTS[n]]
        writes = bool(does)
        if "insert" in names and "orUpdate" in names:
            does.append((UPDATE, "orUpdate"))
        aliases: dict[str, Entity | None] = {}
        main = holds.entity
        mine: set[int] = set()
        node = _unwrap(at.node)
        while node.type == "call_expression":  # the steps written here; earlier ones were read at their own place
            mine.add(node.id)
            function = _unwrap(child(node, "function"))
            node = _unwrap(child(function, "object")) if function.type == "member_expression" else function
        origin = holds.at or at
        marked = next(filter(None, (self._marked(origin.at(a)) for n, c in holds.links if n == "set" and c is not None for a in _arguments(c)[:1])), "")
        does = [(rel, word + marked if word == "update" else word) for rel, word in does]
        for name, call in holds.links:
            args = _arguments(call) if call is not None else []
            here = call is not None and call.id in mine
            first = self._entity_named(origin.at(args[0])) if args else None
            label = self._literal(origin.at(args[1])) if len(args) > 1 and _unwrap(args[1]).type == "string" else None
            if name == "createQueryBuilder" and args and main is not None:
                aliases[self._literal(origin.at(args[0])) or ""] = main
            elif name in ("from", "into", "update", "delete", "insert"):
                if first is not None:
                    main = first
                    aliases[label or first.name] = first
                elif args and name in ("from", "into") or args and name == "update" and _unwrap(args[0]).type != "object":
                    main = None
            elif name in _QB_JOINS and args:
                if "Map" in name:
                    args = args[1:]
                    first = self._entity_named(origin.at(args[0])) if args else None
                    label = self._literal(origin.at(args[1])) if len(args) > 1 else None
                path = self._literal(origin.at(args[0])) if args else None
                front, _, prop = (path or "").partition(".")
                if first is not None:
                    if here:
                        self._emit(at, READ, first)
                    aliases[label or first.name] = first
                elif prop and aliases.get(front) is not None:
                    found = self._relation(aliases[front], prop)  # type: ignore[arg-type]
                    if here:
                        self._follow(at, aliases[front], [prop])  # type: ignore[arg-type]
                    aliases[label or prop] = found[0] if found else None
                elif here:
                    self._unsure(at, READ, f"{name} of a table from a variable" if path is None else f"{name}({path})")
        if not ended:
            parent = at.node.parent
            while parent is not None and parent.type in ("await_expression", "parenthesized_expression"):
                parent = parent.parent
            if parent is not None and parent.type in ("variable_declarator", "expression_statement"):
                return  # its end is another statement
            return self._unsure(at, WRITE if writes else EITHER, f"a query of {main.name if main else 'an entity from a variable'} that runs elsewhere")
        if main is None:
            return self._unsure(at, WRITE if writes else READ, "a query of an entity from a variable")
        for kind, word in dict.fromkeys(does) or [(READ, "")]:
            self._emit(at, kind, main, word)

    # Prisma

    def _prisma(self, at: Ref, links: list[Link], root: Node) -> bool:
        if len(links) < 1 or not self.schema.models:
            return False
        name, call = links[-1]
        if name not in _PRISMA_READS | _PRISMA_WRITES or call is None:
            return False
        function = _unwrap(child(call, "function"))
        holder = _unwrap(child(function, "object"))
        if holder.type != "member_expression":
            return False
        model = self.schema.models.get(text(child(holder, "property")))
        owner = at.at(child(holder, "object"))
        self._lost = None
        front = self._holds(owner)
        if model is None:
            if front is not None and front.kind == "client":
                self._unsure(at, READ if name in _PRISMA_READS else WRITE, f"{text(child(holder, 'property'))}: no such model in the schema")
                return True
            return False
        rel = READ if name in _PRISMA_READS else WRITE
        if front is not None and front.kind != "client":
            return False
        if front is None or self.schema.why:
            lost = self._lost_client(owner)
            why = f"on a client whose making was not followed: {lost}" if lost else "on an object of unknown type"
            self._unsure(at, rel, self.schema.why or f"{model.name}.{name}() {why}")
            return True
        args = _arguments(call)
        self._prisma_does(at, model, name, at.at(args[0]) if args else None)
        if name == "upsert":
            self._access(at, READ, model.table, model.named)
        if args:
            self._prisma_args(at, model, at.at(args[0]))
        return True

    def _lost_client(self, at: Ref) -> str | None:
        """Where following stopped, for a name that leads to a value or an import; None for any other object."""
        node = _unwrap(at.node)
        found = self.project.resolve(text(node), at.at(node)) if node.type == "identifier" else None
        leads = found is not None and (found.kind in ("func", "import") or found.kind == "var" and found.ref is not None)
        return self._lost if leads else None

    def _marked(self, given: Ref | None) -> str:
        """` deletedAt` for `{ deletedAt: new Date() }`, see `mark`."""
        literal = self.project.object_literal(given) if given is not None else None
        entries = self.project.entries(literal)[0] if literal is not None else {}
        return mark((name, _value(_unwrap(one.node))) for name, one in entries.items() if text(one.node) != "undefined")

    def _prisma_does(self, at: Ref, model: PrismaModel, name: str, given: Ref | None) -> None:
        effects = _PRISMA_EFFECTS.get(name, (READ,))
        if name == "upsert" and given is not None and self._leaves_what_is_there(given):
            effects = (CREATE,)
        marked = ""
        if effects == (UPDATE,) and given is not None and (literal := self.project.object_literal(given)) is not None:
            marked = self._marked(self.project.entries(literal)[0].get("data", given))
        for rel in effects:
            own = rel == DELETE and self.own_deletes
            why = "the client is changed by the code: a delete may keep the row" if own else ""
            self._access(at, WRITE if own else rel, model.table, model.named, word="" if rel == READ else name + marked, why=why)

    def _leaves_what_is_there(self, given: Ref) -> bool:
        """An `upsert` with `update: {}`: a row that exists stays as it is."""
        node = _unwrap(given.node)
        parts = [self.project.object_literal(given.at(n)) for n in (named(node) if node.type == "array" else [node])]
        updates = [self.project.entries(part)[0].get("update") if part is not None else None for part in parts]
        literals = [self.project.object_literal(u) if u is not None else None for u in updates]
        return bool(literals) and all(one is not None and not named(one.node) for one in literals)

    def _prisma_args(self, at: Ref, model: PrismaModel, given: Ref) -> None:
        literal = self.project.object_literal(given)
        if literal is None:
            if model.relations:
                self._unsure(at, READ, f"{model.name}: options from a variable")
            return
        entries, spreads = self.project.entries(literal)
        if spreads and model.relations:
            self._unsure(at, READ, f"{model.name}: options from a variable")
        for key in ("where", "include", "select", "orderBy", "data", "create", "update"):
            if key in entries:
                (self._prisma_data if key in ("data", "create", "update") else self._prisma_tree)(at, model, entries[key], key)

    def _objects(self, at: Ref, model: PrismaModel, given: Ref, key: str, rel: str) -> list[dict[str, Ref]]:
        node = _unwrap(given.node)
        found = []
        for item in named(node) if node.type == "array" else [node]:
            literal = self.project.object_literal(given.at(item))
            if literal is None:
                if model.relations and item.type not in ("true", "false", "undefined", "null", "string", "number"):
                    self._unsure(at, rel, f"{model.name}: {key} from a variable")
                continue
            entries, spreads = self.project.entries(literal)
            if spreads and model.relations:
                self._unsure(at, rel, f"{model.name}: {key} from a variable")
            found.append(entries)
        return found

    def _prisma_tree(self, at: Ref, model: PrismaModel, given: Ref, key: str) -> None:
        for entries in self._objects(at, model, given, key, READ):
            for name, value in entries.items():
                if name in ("AND", "OR", "NOT") or name == "_count":
                    if name != "_count":
                        self._prisma_tree(at, model, value, key)
                    elif (counted := self.project.object_literal(value)) is not None and "select" in self.project.entries(counted)[0]:
                        self._prisma_tree(at, model, self.project.entries(counted)[0]["select"], key)
                    continue
                relation = model.relations.get(name)
                if relation is None or text(value.node) in ("false", "undefined"):
                    continue
                related = self.schema.named(relation.model)
                if (between := self.schema.between(model, name)) is not None:
                    self._access(at, READ, *between)
                self._access(at, READ, related.table, related.named)
                inner = self.project.object_literal(value)
                if inner is None:
                    continue
                if key in ("include", "select"):
                    self._prisma_args(at, related, inner)
                    continue
                held, _ = self.project.entries(inner)
                steps = [held[k] for k in ("some", "every", "none", "is", "isNot") if k in held]
                for step in steps or [inner]:
                    self._prisma_tree(at, related, step, key)

    def _prisma_data(self, at: Ref, model: PrismaModel, given: Ref, key: str) -> None:
        for entries in self._objects(at, model, given, key, WRITE):
            for name, value in entries.items():
                if (relation := model.relations.get(name)) is None:
                    continue
                related = self.schema.named(relation.model)
                between = self.schema.between(model, name)
                literal = self.project.object_literal(value)
                if literal is None:
                    self._unsure(at, WRITE, f"{model.name}.{name} from a variable")
                    continue
                steps = self.project.entries(literal)[0]
                if between is not None:
                    for rel, step in dict.fromkeys((rel, s) for s in steps for rel in _BETWEEN.get(s, ())) or [(WRITE, "")]:
                        self._access(at, rel, *between, word="" if rel == READ else step)
                for step, inner in steps.items():
                    if step in _NESTED_WRITES:
                        self._prisma_does(at, related, step, inner)
                        for part in self._objects(at, related, inner, step, WRITE):
                            for place in [part[k] for k in ("data", "create", "update") if k in part]:
                                self._prisma_data(at, related, place, step)
                        if step in ("create", "update"):
                            self._prisma_data(at, related, inner, step)
                    elif step in _LINKS:
                        # The key is stored on the side that holds it.
                        side = READ if relation.holds_key or between is not None else UPDATE
                        self._access(at, side, related.table, related.named, word="" if side == READ else step)
