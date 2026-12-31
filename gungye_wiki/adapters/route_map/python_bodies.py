"""Bodies of FastAPI handlers: parameters whose type is a Pydantic model, and `response_model` or the declared result."""

from __future__ import annotations

import ast
from collections.abc import Mapping
from dataclasses import dataclass, field

from gungye_wiki.adapters.route_map.fastapi_routes import _VERBS, _argument, _Function, _functions, _Reading
from gungye_wiki.adapters.route_map.python_clients import _Source, parse_modules
from gungye_wiki.domain.bodies import DIFFERS, EACH, LEFT_OUT, REFUSED, REQUEST, RESPONSE, UNCONFIRMED, Body, BodyField, OpenBody
from gungye_wiki.domain.route_map import MapConfig, Route
from gungye_wiki.ports.route_map import ReadResult

_MODELS = frozenset({"pydantic.BaseModel", "pydantic.main.BaseModel", "pydantic.generics.GenericModel"})
_ENUMS = frozenset(f"enum.{n}" for n in ("Enum", "IntEnum", "StrEnum"))
_LISTS = frozenset({*(f"typing.{n}" for n in ("List", "Set", "FrozenSet", "Sequence", "Iterable")),
                    *(f"collections.abc.{n}" for n in ("Sequence", "Iterable", "Set"))})
_PLAIN = frozenset({
    "datetime.datetime", "datetime.date", "datetime.time", "datetime.timedelta", "decimal.Decimal", "uuid.UUID", "typing.Literal",
    "pydantic.EmailStr", "pydantic.HttpUrl", "pydantic.AnyUrl", "pydantic.PositiveInt", "pydantic.NonNegativeInt", "pydantic.UUID4"})
_BUILT_IN = frozenset({"str", "int", "float", "bool", "bytes"})
_BUILT_IN_LISTS = frozenset({"list", "set", "frozenset"})
_NO_BODY = frozenset(f"fastapi.{n}" for n in ("Depends", "Query", "Path", "Header", "Cookie", "Security", "BackgroundTasks", "Response", "WebSocket"))
_FORMS = frozenset({"fastapi.Form", "fastapi.File", "fastapi.UploadFile"})
_WHOLE = frozenset({"fastapi.Request", "starlette.requests.Request"})
_BEFORE = frozenset(f"pydantic.{n}" for n in ("field_validator", "validator", "model_validator", "root_validator"))
_BODILESS = ("GET", "HEAD", "OPTIONS", "DELETE")
_DEPTH = 12


@dataclass(frozen=True)
class _Type:
    file: str
    node: ast.expr
    given: Mapping[str, _Type] = field(default_factory=dict)  # type variable -> what stands for it here

    def at(self, node: ast.expr) -> _Type:
        return _Type(self.file, node, self.given)


@dataclass(frozen=True)
class _Model:
    file: str
    node: ast.ClassDef
    given: Mapping[str, _Type]


@dataclass
class _Meaning:
    kind: str  # plain | list | model | none | open
    type: _Type | None = None
    model: _Model | None = None
    optional: bool = False
    extra: list[ast.expr] = field(default_factory=list)  # what `Annotated` adds


@dataclass
class _Out:
    fields: list[BodyField] = field(default_factory=list)
    open: list[OpenBody] = field(default_factory=list)


@dataclass(frozen=True)
class _Item:
    name: str
    owner: _Model
    node: ast.AnnAssign


@dataclass(frozen=True)
class _Rule:
    """What the mark of the route says about all items."""

    by_alias: bool = True
    leaves_out: bool = False  # `response_model_exclude_none`


def _span(node: ast.expr | ast.stmt | ast.arg) -> tuple[int, int]:
    return node.lineno, node.end_lineno or node.lineno


def _is_true(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is True


def _is_none(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _parameters(function: _Function) -> list[tuple[ast.arg, ast.expr | None]]:
    spec = function.args
    given = [*spec.posonlyargs, *spec.args]
    defaults: list[ast.expr | None] = [*[None] * (len(given) - len(spec.defaults)), *spec.defaults]
    return [*zip(given, defaults), *zip(spec.kwonlyargs, spec.kw_defaults)]


class PythonBodies:
    def __init__(self, repo: str, files: dict[str, str]) -> None:
        self.repo = repo
        self.source = _Source(None)
        parse_modules(repo, {n: t for n, t in files.items() if n.endswith(".py")}, self.source, ReadResult())
        self.reading = _Reading(repo, self.source, MapConfig(), None, ReadResult())

    # ---- types -------------------------------------------------------------

    def _quoted(self, at: _Type, written: str) -> _Type | None:
        """A type written as a text: its names mean what they mean where the text stands."""
        try:
            tree = ast.parse(written, mode="eval").body
        except (SyntaxError, ValueError):
            return None
        scopes = self.source.modules[at.file].scope_of
        for node in ast.walk(tree):
            scopes[node] = scopes[at.node]
            if isinstance(node, ast.expr):
                node.lineno, node.end_lineno = _span(at.node)
        return at.at(tree)

    def meaning(self, at: _Type, depth: int = 0) -> _Meaning:
        node = at.node
        if depth > _DEPTH:
            return _Meaning("open")
        if isinstance(node, ast.Constant):
            if node.value is None:
                return _Meaning("none")
            inner = self._quoted(at, node.value) if isinstance(node.value, str) else None
            return self.meaning(inner, depth + 1) if inner is not None else _Meaning("open")
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return self._union([at.at(node.left), at.at(node.right)], depth)
        if isinstance(node, ast.Subscript):
            return self._subscript(at, node, depth)
        if not isinstance(node, (ast.Name, ast.Attribute)):
            return _Meaning("open")
        if self.source.dotted(at.file, node) in _PLAIN:
            return _Meaning("plain")
        if isinstance(node, ast.Name):
            if node.id in at.given:
                return self.meaning(at.given[node.id], depth + 1)
            if node.id in _BUILT_IN and not self.source.bound(at.file, node):
                return _Meaning("plain")
        found = self.reading._meant(at.file, node)
        if found is None:
            return _Meaning("open")
        if isinstance(found[1], ast.ClassDef):
            return self._class(found[0], found[1], {})
        named_type = isinstance(found[1], (ast.Subscript, ast.BinOp, ast.Name))
        return self.meaning(_Type(found[0], found[1]), depth + 1) if named_type and isinstance(found[1], ast.expr) else _Meaning("open")

    def _class(self, file: str, cls: ast.ClassDef, given: Mapping[str, _Type]) -> _Meaning:
        family = ((file, cls), *self.reading._above(file, cls))
        bases = [self.source.dotted(where, b.value if isinstance(b, ast.Subscript) else b) for where, one in family for b in one.bases]
        if any(b in _ENUMS for b in bases):
            return _Meaning("plain")
        return _Meaning("model", model=_Model(file, cls, given)) if any(b in _MODELS for b in bases) else _Meaning("open")

    def _union(self, parts: list[_Type], depth: int) -> _Meaning:
        meant = [self.meaning(p, depth + 1) for p in parts]
        real = [m for m in meant if m.kind != "none"]
        optional = len(real) < len(meant) or any(m.optional for m in real)
        if real and all(m.kind == "plain" for m in real):
            return _Meaning("plain", optional=optional)
        if len(real) != 1:
            return _Meaning("open" if real else "none", optional=optional)
        real[0].optional = optional
        return real[0]

    def _subscript(self, at: _Type, node: ast.Subscript, depth: int) -> _Meaning:
        given = [at.at(n) for n in (node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice])]
        name = self.source.dotted(at.file, node.value)
        if name in _PLAIN:
            return _Meaning("plain")
        if name == "typing.Optional" and len(given) == 1:
            found = self.meaning(given[0], depth + 1)
            found.optional = True
            return found
        if name == "typing.Union":
            return self._union(given, depth)
        if name in ("typing.Annotated", "typing_extensions.Annotated"):
            found = self.meaning(given[0], depth + 1)
            found.extra = [*found.extra, *(g.node for g in given[1:])]
            return found
        own = isinstance(node.value, ast.Name) and node.value.id in _BUILT_IN_LISTS and not self.source.bound(at.file, node.value)
        if (own or name in _LISTS) and len(given) == 1:
            return _Meaning("list", given[0])
        meant = self.reading._meant(at.file, node.value)
        if meant is None or not isinstance(meant[1], ast.ClassDef):
            return _Meaning("open")
        file, cls = meant[0], meant[1]
        names = [one.id for base in cls.bases if isinstance(base, ast.Subscript) and self.source.dotted(file, base.value) == "typing.Generic"
                 for one in (base.slice.elts if isinstance(base.slice, ast.Tuple) else [base.slice]) if isinstance(one, ast.Name)]
        names = names or [p.name for p in getattr(cls, "type_params", [])]
        return self._class(file, cls, dict(zip(names, given))) if len(names) == len(given) else _Meaning("open")

    # ---- items -------------------------------------------------------------

    @staticmethod
    def _open(out: _Out, file: str, node: ast.expr | ast.stmt | ast.arg, at: tuple[str, ...], detail: str) -> None:
        one = OpenBody(file, *_span(node), at, detail)
        if one not in out.open:
            out.open.append(one)

    def _family(self, model: _Model, at: tuple[str, ...], out: _Out, depth: int = 0) -> tuple[dict[str, _Item], bool]:
        """(items with those of the classes above, whether a function may change a value before it is checked)."""
        found: dict[str, _Item] = {}
        before = False
        for base in reversed(model.node.bases):
            plain = base.value if isinstance(base, ast.Subscript) else base
            name = self.source.dotted(model.file, plain)
            if name in _MODELS or name == "typing.Generic":
                continue
            meant = self.meaning(_Type(model.file, base, model.given)) if depth < _DEPTH else _Meaning("open")
            if meant.model is None:
                self._open(out, model.file, model.node, at, f"the class above {model.node.name} is not in this source")
                continue
            above, changed = self._family(meant.model, at, out, depth + 1)
            found.update(above)
            before = before or changed
        for item in model.node.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                note = item.annotation.value if isinstance(item.annotation, ast.Subscript) else item.annotation
                if self.source.dotted(model.file, note) != "typing.ClassVar" and item.target.id != "model_config" and item.target.id[:1] != "_":
                    found[item.target.id] = _Item(item.target.id, model, item)
            elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                called = [self.source.dotted(model.file, m.func if isinstance(m, ast.Call) else m) for m in item.decorator_list]
                before = before or any(c in _BEFORE for c in called)
                if "pydantic.computed_field" in called:
                    self._open(out, model.file, item, at, f"{model.node.name}.{item.name}: computed_field")
        return found, before

    def _renamed(self, model: _Model) -> bool:
        """Whether a rule of the model, or of one above it, makes the names in JSON."""
        for _, cls in ((model.file, model.node), *self.reading._above(model.file, model.node)):
            for item in cls.body:
                settings = isinstance(item, ast.ClassDef) and item.name == "Config"
                if isinstance(item, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "model_config" for t in item.targets):
                    if not isinstance(item.value, (ast.Call, ast.Dict)):
                        return True  # settings from elsewhere
                    settings = True
                if settings and any("alias_generator" in (getattr(n, "arg", ""), getattr(n, "id", ""), getattr(n, "value", ""))
                                    for n in ast.walk(item)):
                    return True
        return False

    def items(self, at: _Type, side: str, path: tuple[str, ...], rule: _Rule, out: _Out, seen: tuple[ast.ClassDef, ...] = ()) -> _Meaning:
        """Add everything below a type."""
        meant = self.meaning(at)
        if meant.kind == "open":
            self._open(out, at.file, at.node, path, ast.unparse(at.node))
        elif meant.type is not None:
            self.items(meant.type, side, (*path, EACH), rule, out, seen)
        elif meant.model is not None and meant.model.node not in seen:
            found, before = self._family(meant.model, path, out)
            renamed = self._renamed(meant.model)
            for item in found.values():
                self._item(item, side, path, rule, before, renamed, out, (*seen, meant.model.node))
        return meant

    def _field_call(self, item: _Item, extra: list[ast.expr]) -> ast.Call | None:
        names = ("pydantic.Field", "pydantic.fields.Field")
        given = [n for n in (item.node.value, *extra) if isinstance(n, ast.Call) and self.source.dotted(item.owner.file, n.func) in names]
        return given[0] if len(given) == 1 else None

    def _item(self, item: _Item, side: str, path: tuple[str, ...], rule: _Rule, before: bool, renamed: bool, out: _Out,
              seen: tuple[ast.ClassDef, ...]) -> None:
        file, at = item.owner.file, _Type(item.owner.file, item.node.annotation, item.owner.given)
        symbol, meant = f"{item.owner.node.name}.{item.name}", self.meaning(at)
        call = self._field_call(item, meant.extra)
        told = {k.arg: k.value for k in call.keywords if k.arg} if call is not None else {}
        if side == RESPONSE and _is_true(told.get("exclude")):
            return
        wanted = (("serialization_alias", "alias") if side == RESPONSE else ("validation_alias", "alias")) if rule.by_alias else ()
        alias = next((told[w] for w in wanted if w in told), None)
        written = alias.value if isinstance(alias, ast.Constant) and isinstance(alias.value, str) else ""
        sure = bool(written) if alias is not None else not (renamed and rule.by_alias)
        if not sure or side == RESPONSE and "exclude" in told or call is not None and any(k.arg is None for k in call.keywords):
            self._open(out, file, item.node, path, f"{symbol}: its name in JSON is not certain")
            return
        here = (*path, written or item.name)
        default = item.node.value
        if call is not None:
            default = told.get("default", told.get("default_factory", call.args[0] if call.args else None))
            if default is None and call is not item.node.value:
                default = item.node.value  # `Annotated[str, Field(...)] = "x"`
        if isinstance(default, ast.Constant) and default.value is ...:
            default = None
        if side == RESPONSE:
            if_empty = LEFT_OUT if rule.leaves_out else UNCONFIRMED
        elif meant.kind == "open" or meant.optional or before or _is_none(default) or any(e is not call for e in meant.extra):
            if_empty = UNCONFIRMED
        else:
            if_empty = REFUSED if default is None else DIFFERS
        nullable = None if meant.kind == "open" else meant.optional or _is_none(default)
        out.fields.append(BodyField(self.repo, file, *_span(item.node), symbol, here, ast.unparse(item.node.annotation), nullable, if_empty,
                                    (item.node.target.lineno - 1, item.node.target.col_offset)))
        self.items(at, side, here, rule, out, seen)

    # ---- handlers ----------------------------------------------------------

    def bodies(self, route: Route) -> tuple[Body, ...]:
        module = self.source.modules.get(route.handler_file)
        function = next((f for _, f in _functions(module.tree) if f.lineno == route.handler_lines[0]), None) if module is not None else None
        if function is None:
            where = route.handler_lines if route.handler_file else route.lines
            there = OpenBody(route.handler_file or route.file, *where, (), "the handler was not read")
            return tuple(Body(side, "", (), (there,)) for side in (REQUEST, RESPONSE))
        return tuple(b for b in (self._request(route, function), self._response(route, function)) if b is not None)

    def _taken(self, file: str, function: _Function, depth: int = 0) -> tuple[list[tuple[ast.arg, _Type, bool]], list[ast.arg]]:
        """(parameters that hold the body, each with its type and `embed`; those that hold it without a type)."""
        taken: list[tuple[ast.arg, _Type, bool]] = []
        unknown: list[ast.arg] = []
        for one, default in _parameters(function):
            if self._depends_on_body(file, one, default, depth):
                unknown.append(one)
                continue
            if one.annotation is None:
                if isinstance(default, ast.Call) and self.source.dotted(file, default.func) == "fastapi.Body":
                    unknown.append(one)
                continue
            at = _Type(file, one.annotation)
            meant = self.meaning(at)
            calls = [n for n in (default, *meant.extra) if isinstance(n, ast.Call)]
            names = {self.source.dotted(file, c.func) for c in calls} | {self.source.dotted(file, one.annotation)}
            if names & (_FORMS | _WHOLE):
                unknown.append(one)
            elif not names & _NO_BODY and (meant.model is not None or self._holds_model(meant) or "fastapi.Body" in names or self._is_dict(at)):
                taken.append((one, at, any(_is_true(k.value) for c in calls for k in c.keywords if k.arg == "embed")))
        return taken, unknown

    def _depends_on_body(self, file: str, one: ast.arg, default: ast.expr | None, depth: int) -> bool:
        """Whether `Depends(other)` leads to a function that takes the body."""
        extra = self.meaning(_Type(file, one.annotation)).extra if one.annotation is not None else []
        for call in (default, *extra):
            if isinstance(call, ast.Call) and self.source.dotted(file, call.func) == "fastapi.Depends" and call.args and depth < _DEPTH:
                found = self.reading._meant(file, call.args[0]) if isinstance(call.args[0], (ast.Name, ast.Attribute)) else None
                if found is not None and isinstance(found[1], (ast.FunctionDef, ast.AsyncFunctionDef)) and any(self._taken(found[0], found[1], depth + 1)):
                    return True
        return False

    def _holds_model(self, meant: _Meaning) -> bool:
        while meant.type is not None:
            meant = self.meaning(meant.type)
        return meant.model is not None

    def _is_dict(self, at: _Type) -> bool:
        node = at.node.value if isinstance(at.node, ast.Subscript) else at.node
        if isinstance(node, ast.Name) and node.id == "dict" and not self.source.bound(at.file, node):
            return True
        return self.source.dotted(at.file, node) in ("typing.Dict", "typing.Any")

    def _request(self, route: Route, function: _Function) -> Body | None:
        file, out = route.handler_file, _Out()
        taken, unknown = self._taken(file, function)
        if not taken:
            if not unknown or route.verb in _BODILESS:
                return None
            return Body(REQUEST, "", (), tuple(OpenBody(file, *_span(u), (), u.arg) for u in unknown))
        whole = len(taken) == 1 and not taken[0][2]
        for one, at, _ in taken:
            path = () if whole else (one.arg,)
            if not whole:
                meant = self.meaning(at)
                nullable = None if meant.kind == "open" else meant.optional
                out.fields.append(BodyField(self.repo, file, *_span(one), f"{function.name}.{one.arg}", path, ast.unparse(at.node), nullable))
            self.items(at, REQUEST, path, _Rule(), out)
        for one in unknown:
            self._open(out, file, one, (), one.arg)
        return Body(REQUEST, ", ".join(ast.unparse(at.node) for _, at, _ in taken), tuple(out.fields), tuple(out.open))

    def _mark(self, route: Route) -> ast.Call | None:
        module = self.source.modules.get(route.file)
        found = [n for n in ast.walk(module.tree) if isinstance(n, ast.Call) and n.lineno == route.line and isinstance(n.func, ast.Attribute)
                 and n.func.attr in (*_VERBS, "api_route", "add_api_route")] if module is not None else []
        return found[0] if len(found) == 1 else None

    def _response(self, route: Route, function: _Function) -> Body | None:
        out, mark = _Out(), self._mark(route)
        told = {k.arg: k.value for k in mark.keywords if k.arg} if mark is not None else {}
        model = _argument(mark, "response_model") if mark is not None else None
        file, node = (route.file, model) if model is not None else (route.handler_file, function.returns)
        if node is None or mark is None or any(k.arg is None for k in mark.keywords):
            return Body(RESPONSE, "", (), (OpenBody(route.handler_file, function.lineno, function.lineno, (), function.name),))
        by_alias = told.get("response_model_by_alias")
        rule = _Rule(by_alias is None or _is_true(by_alias), _is_true(told.get("response_model_exclude_none")))
        meant = self.items(_Type(file, node), RESPONSE, (), rule, out)
        if meant.kind == "none":
            if model is None:
                return None
            self._open(out, file, node, (), "response_model=None")
        for word in ("response_model_include", "response_model_exclude"):
            if word in told:
                self._open(out, file, told[word], (), word)
        return Body(RESPONSE, ast.unparse(node), tuple(out.fields), tuple(out.open))
