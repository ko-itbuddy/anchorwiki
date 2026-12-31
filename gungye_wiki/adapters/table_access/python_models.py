"""What names in Python code stand for, and the table behind each SQLAlchemy and Django model."""

from __future__ import annotations

import ast
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field

from gungye_wiki.adapters.route_map.python_clients import _Import, _Module, _Scope, _Source
from gungye_wiki.adapters.route_map.ts_values import literal_text
from gungye_wiki.domain.db_schema import TableName
from gungye_wiki.domain.framework_names import django_table, flask_table
from gungye_wiki.domain.table_access import DEFAULT_BASE, NamedAt

LIBRARY = ""  # stands in place of a file: the name belongs to an installed package
MODULE = "<module>"
SQLALCHEMY, DJANGO = "sqlalchemy", "django"
_DECLARATIVE = frozenset({"sqlalchemy.orm.DeclarativeBase", "sqlalchemy.orm.DeclarativeBaseNoMeta"})
_MAKES_BASE = frozenset({"sqlalchemy.orm.declarative_base", "sqlalchemy.ext.declarative.declarative_base"})
_FLASK = "flask_sqlalchemy.SQLAlchemy"
_DJANGO_MODEL = frozenset({"django.db.models.Model", "django.db.models.base.Model", "django.contrib.gis.db.models.Model"})
_DJANGO_ABSTRACT = ("django.contrib.auth.models.Abstract", "django.contrib.auth.base_user.Abstract")
_RELATIONS = frozenset({"ForeignKey", "OneToOneField", "ManyToManyField"})
Found = tuple[str, object]


@dataclass
class Model:
    file: str
    node: ast.ClassDef
    orm: str
    table: TableName | None = None
    base: str = DEFAULT_BASE
    why: str = ""  # why the table is not known
    named: NamedAt | None = None
    parents: list[Model] = field(default_factory=list)  # tables that hold a part of the same record


@dataclass(frozen=True)
class Relation:
    related: Model | None
    through: TableName | None = None  # the table between two models
    many: bool = False
    unsure: str = ""
    by_default: bool = False


class Names(_Source):
    def __init__(self, modules: dict[str, _Module]) -> None:
        super().__init__(None)
        self.modules = modules
        self._files: dict[tuple[str, str], str | None] = {}
        self._tops: dict[tuple[str, str], Found | None] = {}
        self.scopes: dict[ast.AST, _Scope] = {
            s.node: s for m in modules.values() for s in m.scope_of.values() if isinstance(s.node, (ast.ClassDef, ast.Module))}

    def file_of(self, importer: str, module: str) -> str | None:
        """Also a package below a folder that holds the importing file, e.g. `backend/`."""
        key = (importer.rpartition("/")[0], module)
        if key not in self._files:
            self._files[key] = self._find_file(importer, module)
        return self._files[key]

    def _find_file(self, importer: str, module: str) -> str | None:
        if (found := super().file_of(importer, module)) is not None or module.startswith("."):
            return found
        path, folders = module.replace(".", "/"), importer.split("/")[:-1]
        every = {
            c for n in range(1, len(folders) + 1) for stem in [f"{'/'.join(folders[:n])}/{path}"]
            for c in (f"{stem}.py", f"{stem}/__init__.py") if c in self.modules}
        return every.pop() if len(every) == 1 else None

    def target(self, file: str, node: ast.AST, depth: int = 0) -> Found | None:
        """What a name is: (file, class | function | expression | parameter), (LIBRARY, dotted name),
        or None when more than one thing or nothing known."""
        if depth > 20:
            return None
        if isinstance(node, ast.Name):
            found = self.modules[file].look(node.id, node)
            return self._one(file, found[0], depth) if len(found) == 1 else self._star(file, node.id, depth) if not found else None
        if isinstance(node, ast.Attribute):
            front = self.target(file, node.value, depth + 1)
            if front is None:
                return None
            if front[0] == LIBRARY:
                dotted = f"{front[1]}.{node.attr}"
                module, _, last = dotted.rpartition(".")
                where = self.file_of(file, module)
                return self.top(where, last, depth + 1) if where else (LIBRARY, dotted)
            if front[1] is MODULE:
                return self.top(front[0], node.attr, depth + 1)
            if isinstance(front[1], ast.ClassDef):  # `Parent.Meta`
                held = self.own(front[1], node.attr)
                return (front[0], held[0]) if len(held) == 1 and isinstance(held[0], ast.ClassDef) else None
        return None

    def _one(self, file: str, item: object, depth: int) -> Found | None:
        if not isinstance(item, _Import):
            return (file, item) if isinstance(item, ast.AST) or hasattr(item, "node") else None
        if not item.name:
            where = self.file_of(file, item.module)
            return (where, MODULE) if where else (LIBRARY, item.module)
        where = self.file_of(file, item.module)
        if where is not None and (found := self.top(where, item.name, depth + 1)) is not None:
            return found
        dots = item.module + ("" if item.module.endswith(".") else ".")
        inner = self.file_of(file, dots + item.name)
        if inner is not None:
            return inner, MODULE
        return None if where is not None or item.module.startswith(".") else (LIBRARY, f"{item.module}.{item.name}")

    def top(self, file: str, name: str, depth: int = 0) -> Found | None:
        """What a name at the top of a module is."""
        if (file, name) not in self._tops:
            self._tops[file, name] = None  # modules that import each other with `*`
            self._tops[file, name] = self._find_top(file, name, depth)
        return self._tops[file, name]

    def _find_top(self, file: str, name: str, depth: int) -> Found | None:
        found = self.scopes[self.modules[file].tree].names.get(name, []) if self.modules[file].tree in self.scopes else []
        return self._one(file, found[0], depth) if len(found) == 1 else self._star(file, name, depth) if not found else None

    def _star(self, file: str, name: str, depth: int) -> Found | None:
        scope = self.scopes.get(self.modules[file].tree)
        found = []
        for item in scope.names.get("*", []) if scope else []:
            where = self.file_of(file, item.module) if isinstance(item, _Import) else None
            if where and where != file and (one := self.top(where, name, depth + 1)) is not None:
                found += [one] if one not in found else []
        return found[0] if len(found) == 1 else None

    def library(self, file: str, node: ast.AST) -> str:
        found = self.target(file, node)
        return str(found[1]) if found is not None and found[0] == LIBRARY else ""

    def text_of(self, file: str, node: object) -> str | None:
        return literal_text(self.value(file, node)) if isinstance(node, ast.expr) else None

    def own(self, cls: ast.ClassDef, name: str) -> list[object]:
        return self.scopes[cls].names.get(name, []) if cls in self.scopes else []

    def line(self, file: str, cls: ast.ClassDef) -> list[tuple[str, ast.ClassDef]]:
        """The class and the ones of this source it extends, in the order Python looks at them."""
        found: list[tuple[str, ast.ClassDef]] = []

        def visit(where: str, one: ast.ClassDef) -> None:
            if any(one is c for _, c in found) or len(found) > 30:
                return
            found.append((where, one))
            for base in one.bases:
                item = self.target(where, base)
                if item is not None and isinstance(item[1], ast.ClassDef):
                    visit(item[0], item[1])

        visit(file, cls)
        return found


class Models:
    def __init__(self, names: Names) -> None:
        self.names = names
        self._made: dict[ast.ClassDef, Model | None] = {}
        calls = [(f, n) for f, m in names.modules.items() for n in m.scope_of if isinstance(n, ast.Call)]
        self.metadata = [(f, n) for f, n in calls if names.library(f, n.func) in ("sqlalchemy.MetaData", "sqlalchemy.schema.MetaData")]
        engines = {ast.dump(n.args[0]) for f, n in calls
                   if n.args and names.library(f, n.func).startswith("sqlalchemy.") and names.library(f, n.func).endswith(("create_engine", "create_async_engine"))
                   and not any(p.startswith("test") for p in f.split("/"))}
        self.engines = len(engines)
        self.routers = any(
            f.split("/")[-1].startswith("settings") or "/settings/" in f"/{f}" for f, m in names.modules.items()
            for given in [names.scopes[m.tree].names.get("DATABASE_ROUTERS", []) if m.tree in names.scopes else []]
            if given and not all(isinstance(g, (ast.List, ast.Tuple)) and not g.elts for g in given))
        self.all = [m for f, one in names.modules.items() for c in one.scope_of
                    if isinstance(c, ast.ClassDef) and (m := self.of_class(f, c)) is not None]

    def of_class(self, file: str, cls: ast.ClassDef) -> Model | None:
        if cls not in self._made:
            self._made[cls] = None  # a class that extends itself
            self._made[cls] = self._read(file, cls)
        return self._made[cls]

    def named(self, name: str) -> Model | None:
        found = [m for m in self.all if m.node.name == name]
        return found[0] if len(found) == 1 else None

    def _read(self, file: str, cls: ast.ClassDef) -> Model | None:
        line = self.names.line(file, cls)
        roots = [(f, b) for f, c in line for b in c.bases]
        libraries = {self.names.library(f, b) for f, b in roots}
        if libraries & _DJANGO_MODEL or any(x.startswith(_DJANGO_ABSTRACT) for x in libraries):
            return self._django(file, cls, line)
        flask = any(self._is_flask_model(f, b) for f, b in roots)
        made = any(self._makes_base(f, b) for f, b in roots)
        if libraries & _DECLARATIVE or flask or made:
            return self._sqlalchemy(file, cls, line, flask)
        return None

    def own_delete(self, model: Model, *, by_query: bool = False, above: bool = False) -> str:
        """Why nobody can say that a Django `delete` takes the row out of the table; "" when it does.

        `by_query`: the one of a query set, which asks the manager and not the model. `above`: `super().delete()`."""
        line = self.names.line(model.file, model.node)
        for file, cls in line[1:] if above else line:
            if not by_query and self.names.own(cls, "delete"):
                return f"{cls.name} has a delete of its own"
            if self._unread(file, cls):
                return "parent class not read"
            for name, given in self.names.scopes[cls].names.items() if by_query and cls in self.names.scopes else ():
                for made in (g for g in given if isinstance(g, ast.Call)):
                    if why := self._manager_deletes(file, made, name == "objects"):
                        return why
        return ""

    def _unread(self, file: str, cls: ast.ClassDef) -> bool:
        """A class above this one is neither in the source nor of Django or Python."""
        for base in cls.bases:
            named = base.value if isinstance(base, ast.Subscript) else base
            found = self.names.target(file, named)
            if found is not None and isinstance(found[1], ast.ClassDef) or isinstance(named, ast.Name) and named.id == "object":
                continue
            package = self.names.library(file, named).partition(".")[0]
            if package != "django" and package not in sys.stdlib_module_names:
                return True
        return False

    def _manager_deletes(self, file: str, made: ast.Call, is_manager: bool) -> str:
        """`objects = OrderQuerySet.as_manager()`: a delete in the manager, or in a class it uses."""
        waiting = [(file, n) for n in ast.walk(made) if isinstance(n, (ast.Name, ast.Attribute))]
        seen: set[ast.ClassDef] = set()
        while waiting:
            where, node = waiting.pop()
            found = self.names.target(where, node)
            if found is None or not isinstance(found[1], ast.ClassDef):
                package = str(found[1]).partition(".")[0] if found is not None and found[0] == LIBRARY else "django"
                if where == file and is_manager and package != "django" and package not in sys.stdlib_module_names:
                    return "manager class not read"
                continue
            for holder, cls in self.names.line(found[0], found[1]):
                if cls in seen or len(seen) > 30:
                    continue
                seen.add(cls)
                if self.names.own(cls, "delete"):
                    return f"{cls.name} has a delete of its own"
                if is_manager and self._unread(holder, cls):
                    return "manager class not read"
                if is_manager:
                    waiting += [(holder, n) for n in ast.walk(cls) if isinstance(n, ast.Name)]
        return ""

    # SQLAlchemy

    def made_by(self, file: str, node: ast.AST) -> str:
        """`a.B` for a name bound to `B(...)` of a package."""
        found = self.names.target(file, node)
        if found is None or not isinstance(found[1], ast.Call):
            return ""
        return self.names.library(found[0], found[1].func)

    def _makes_base(self, file: str, base: ast.AST) -> bool:
        if isinstance(base, ast.Call):
            return self.names.library(file, base.func) in _MAKES_BASE
        return self.made_by(file, base) in _MAKES_BASE

    def _is_flask_model(self, file: str, base: ast.AST) -> bool:
        return isinstance(base, ast.Attribute) and base.attr == "Model" and self.made_by(file, base.value) == _FLASK

    def _schema(self, line: list[tuple[str, ast.ClassDef]]) -> str | None:
        """Schema of a mapped class: "" when none is set, None when it is computed."""
        for file, cls in line:
            for given in self.names.own(cls, "__table_args__")[:1]:
                last = given.elts[-1] if isinstance(given, ast.Tuple) and given.elts else given
                if isinstance(last, ast.Dict):
                    for key, value in zip(last.keys, last.values):
                        if key is None or self.names.text_of(file, key) is None:
                            return None
                        if self.names.text_of(file, key) == "schema":
                            return self.names.text_of(file, value)
                elif not isinstance(given, ast.Tuple):
                    return None
        return self.default_schema()

    def default_schema(self) -> str | None:
        given = [(f, k.value) for f, n in self.metadata for k in n.keywords if k.arg == "schema"]
        if not given:
            return ""
        return self.names.text_of(*given[0]) if len(self.metadata) == 1 else None

    def _sqlalchemy(self, file: str, cls: ast.ClassDef, line: list[tuple[str, ast.ClassDef]], flask: bool) -> Model:
        model = Model(file, cls, SQLALCHEMY)
        above = [m for f, c in line[1:] if (m := self.of_class(f, c)) is not None and (m.table is not None or m.why.endswith("computes its table"))]
        for where, one in line:
            for bind in self.names.own(one, "__bind_key__")[:1]:
                key = self.names.text_of(where, bind)
                if key is None:
                    model.why = f"{cls.name} computes its connection"
                    return model
                model.base = f"db:{key}"
        if self.engines > 1:
            model.why = "more than one engine is made"
            return model
        for where, one in line:
            if self.names.own(one, "__table__"):
                given = self.names.own(one, "__table__")[0]
                found = self.table_object(where, given) if isinstance(given, ast.expr) else None
                if found is None or found.table is None:
                    model.why = f"{cls.name} computes its table"
                else:
                    model.table, model.named = found.table, found.named
                return model
            if not (given := self.names.own(one, "__tablename__")):
                continue
            name = self.names.text_of(where, given[0]) if len(given) == 1 else None
            schema = self._schema(line)
            if not name or schema is None:
                model.why = f"{cls.name} computes its table"
                return model
            model.table = TableName(schema, name)
            model.named = NamedAt(where, given[0].lineno, given[0].end_lineno)  # type: ignore[attr-defined]
            if one is cls:
                model.parents = [m for m in above if m.table != model.table]
            return model
        if flask and not self.names.own(cls, "__abstract__") and not any(k.arg == "disable_autonaming" for k in self._flask_calls()):
            schema = self._schema(line)
            if schema is not None:
                model.table = TableName(schema, flask_table(cls.name))
                model.named = NamedAt(file, cls.lineno, cls.lineno, cls.name)
                return model
        model.why = f"{cls.name} has no __tablename__"
        return model

    def _flask_calls(self) -> Iterator[ast.keyword]:
        for file, module in self.names.modules.items():
            for node in module.scope_of:
                if isinstance(node, ast.Call) and self.names.library(file, node.func) == _FLASK:
                    yield from node.keywords

    def table_object(self, file: str, node: ast.AST) -> Model | None:
        """`Table("orders", metadata, ...)`, or a name bound to one."""
        if not isinstance(node, ast.Call):
            found = self.names.target(file, node)
            if found is None or not isinstance(found[1], ast.Call):
                return None
            file, node = found[0], found[1]
        flask = isinstance(node.func, ast.Attribute) and node.func.attr == "Table" and self.made_by(file, node.func.value) == _FLASK
        if not flask and self.names.library(file, node.func) not in ("sqlalchemy.Table", "sqlalchemy.schema.Table"):
            return None
        model = Model(file, ast.ClassDef("Table", [], [], [], []), SQLALCHEMY)
        schema = next((self.names.text_of(file, k.value) for k in node.keywords if k.arg == "schema"), self.default_schema())
        name = self.names.text_of(file, node.args[0]) if node.args else None
        if self.engines > 1:
            model.why = "more than one engine is made"
        elif not name or schema is None or any(k.arg is None for k in node.keywords):
            model.why = "a Table with a computed name"
        else:
            model.table, model.named = TableName(schema, name), NamedAt(file, node.lineno, node.args[0].end_lineno or node.lineno)
        return model

    # Django

    def _meta(self, file: str, cls: ast.ClassDef, name: str) -> tuple[str, object] | None:
        for given in self.names.own(cls, "Meta"):
            if isinstance(given, ast.ClassDef):
                for where, one in self.names.line(file, given):
                    if found := self.names.own(one, name):
                        return where, found[-1]
        return None

    def _is_true(self, found: tuple[str, object] | None) -> bool:
        return found is not None and isinstance(found[1], ast.Constant) and found[1].value is True

    def _own_meta(self, cls: ast.ClassDef, name: str) -> bool:
        """`abstract` and `proxy` count only where the class itself says them."""
        return any(isinstance(m, ast.ClassDef) and self._is_true(("", found[-1]))
                   for m in self.names.own(cls, "Meta") if (found := self.names.own(m, name)))  # type: ignore[arg-type]

    def _django(self, file: str, cls: ast.ClassDef, line: list[tuple[str, ast.ClassDef]]) -> Model:
        model = Model(file, cls, DJANGO)
        if self._own_meta(cls, "abstract"):
            model.why = f"{cls.name} is abstract"
            return model
        above = [m for f, c in line[1:] if (m := self.of_class(f, c)) is not None and not m.why.endswith("is abstract")]
        if self._own_meta(cls, "proxy"):
            if len(above) >= 1:
                model.table, model.named, model.why, model.parents = above[0].table, above[0].named, above[0].why, above[0].parents
            else:
                model.why = f"{cls.name} is a proxy"
            return model
        model.parents = above
        given = self._meta(file, cls, "db_table")
        if given is None and not self.names.own(cls, "Meta"):
            # Without a Meta of its own a model takes the one of its abstract parent.
            given = next((g for f, c in line[1:] if self._own_meta(c, "abstract") and (g := self._meta(f, c, "db_table"))), None)
        if self.routers:
            model.why = "a database router chooses the connection"
        elif given is not None:
            name = self.names.text_of(*given)  # type: ignore[arg-type]
            if name and '"' not in name and "." not in name:
                model.table = TableName("", name)
                model.named = NamedAt(given[0], given[1].lineno, given[1].end_lineno)  # type: ignore[attr-defined]
            else:
                model.why = f"{cls.name} computes its table"
        elif (label := self._app_label(file, cls)) and (name := django_table(label, cls.name)):
            model.table = TableName("", name)
            model.named = NamedAt(file, cls.lineno, cls.lineno, cls.name)
        else:
            model.why = f"the app of {cls.name} is not certain"
        return model

    def _app_label(self, file: str, cls: ast.ClassDef) -> str:
        if (given := self._meta(file, cls, "app_label")) is not None:
            return self.names.text_of(*given) or ""  # type: ignore[arg-type]
        folders = file.split("/")[:-1]
        if file.split("/")[-1] != "models.py":
            if "models" not in folders:
                return ""  # only a `models` module is loaded for its app
            folders = folders[: len(folders) - 1 - folders[::-1].index("models")]
        if not folders:
            return ""
        apps = "/".join([*folders, "apps.py"])
        if apps not in self.names.modules:
            return folders[-1] if not {"apps.py"} & {f.split("/")[-1] for f in self.names.modules if f.startswith("/".join(folders) + "/")} else ""
        configs = [c for c in self.names.modules[apps].tree.body if isinstance(c, ast.ClassDef)
                   and any(self.names.library(apps, b) in ("django.apps.AppConfig", "django.apps.config.AppConfig") for b in c.bases)]
        if len(configs) != 1:
            return "" if configs else folders[-1]
        for key in ("label", "name"):
            if found := self.names.own(configs[0], key):
                return (self.names.text_of(apps, found[-1]) or "").rpartition(".")[2]
        return ""

    def relation(self, model: Model, name: str) -> Relation | None:
        """The relation field `name` of a Django model; None when it is no relation field."""
        for file, cls in self.names.line(model.file, model.node):
            for given in self.names.own(cls, name):
                if isinstance(given, ast.Call) and (kind := self.names.library(file, given.func).rpartition(".")[2]) in _RELATIONS:
                    return self._related(model, file, name, given, kind)
                return None
        return None

    def reverse(self, model: Model, name: str) -> Relation | None:
        """`order__item`: a model whose relation field points back at this one."""
        found = []
        for other in self.all:
            if other.orm != DJANGO:
                continue
            for file, cls in self.names.line(other.file, other.node):
                if cls is not other.node and not self._own_meta(cls, "abstract"):
                    continue  # the relation belongs to the parent that has a table of its own
                for key, items in self.names.scopes[cls].names.items():
                    relation = self.relation(other, key) if isinstance(items[0], ast.Call) else None
                    if relation is None or relation.related is not model:
                        continue
                    given = {k.arg: self.names.text_of(file, k.value) for k in items[0].keywords}  # type: ignore[attr-defined]
                    asked = given.get("related_query_name") or given.get("related_name") or other.node.name.lower()
                    if asked == name:
                        found.append(Relation(other, relation.through, True, by_default=relation.by_default))
        return found[0] if len(found) == 1 else None

    def has_field(self, model: Model, name: str) -> bool:
        return any(self.names.own(c, name) for _, c in self.names.line(model.file, model.node))

    def _model_given(self, model: Model, file: str, node: ast.AST | None) -> Model | None:
        text = self.names.text_of(file, node) if node is not None else None
        if text == "self":
            return model
        if text:
            label, _, last = text.rpartition(".")
            found = [m for m in self.all if m.orm == DJANGO and m.node.name == last
                     and (self._app_label(m.file, m.node) == (label or self._app_label(model.file, model.node)))]
            return found[0] if len(found) == 1 else None
        if node is not None and (one := self.names.target(file, node)) is not None and isinstance(one[1], ast.ClassDef):
            return self.of_class(one[0], one[1])
        return None

    def _related(self, model: Model, file: str, name: str, given: ast.Call, kind: str) -> Relation:
        keys = {k.arg: k.value for k in given.keywords}
        related = self._model_given(model, file, given.args[0] if given.args else keys.get("to"))
        if related is None:
            return Relation(None, unsure=f"{model.node.name}.{name}")
        if kind != "ManyToManyField":
            return Relation(related)
        if "through" in keys:
            between = self._model_given(model, file, keys["through"])
            return Relation(related, between.table if between else None, True, "" if between and between.table else f"{model.node.name}.{name}")
        if "db_table" in keys:
            table = self.names.text_of(file, keys["db_table"])
            return Relation(related, TableName("", table) if table else None, True, "" if table else f"{model.node.name}.{name}")
        if model.table is None:
            return Relation(related, None, True, f"{model.node.name}.{name}")
        table = f"{model.table.name}_{name}"
        return Relation(related, TableName("", table), True, by_default=True) if len(table) <= 63 else Relation(
            related, None, True, f"{model.node.name}.{name}")
