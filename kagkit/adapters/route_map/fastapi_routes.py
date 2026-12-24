"""API paths of a FastAPI service.

A path is put together from the app, every router on the way and the function itself. A router that
no app takes in, or a part that is not a plain text, gives a gap and never a shorter path. The default
of a field in a settings class counts as its value; the path then says that it is the default one.
"""

from __future__ import annotations

import ast
import warnings
from collections.abc import Iterator
from dataclasses import dataclass

from kagkit.adapters.route_map.backend import with_server
from kagkit.adapters.route_map.python_clients import _Import, _Module, _Scope, _Source, code_lines
from kagkit.adapters.route_map.spring_settings import is_private
from kagkit.adapters.route_map.ts_values import literal_text
from kagkit.domain.now_reading import one_by_one
from kagkit.domain.route_map import DEFAULT_ENVIRONMENT, PARAM, Gap, Lines, MapConfig, Path, Route, Unread, split_path
from kagkit.domain.signs import is_word
from kagkit.ports.lsp import LanguageServer, Servers
from kagkit.ports.route_map import ReadResult

READS = {"python": ("fastapi",)}  # the libraries it reads, as adapters/libraries/known.toml names them

_APPS = frozenset({"fastapi.FastAPI", "fastapi.applications.FastAPI"})
_ROUTERS = frozenset({"fastapi.APIRouter", "fastapi.routing.APIRouter"})
_VERBS = frozenset({"get", "post", "put", "patch", "delete", "head", "options"})
_LISTED = frozenset({"api_route", "route"})  # the verbs stand in `methods`
_ADDED = frozenset({"add_api_route", "add_route"})
# Libraries whose marks look the same, `@web.get("/x")`; a router of any other library is one we do not know.
_OTHERS = frozenset({"flask", "quart", "sanic", "aiohttp", "bottle"})
_CONVERTERS = ("str", "int", "float", "uuid")  # that take one part of an address; `path` takes several
_DEPTH = 12
_Function = ast.FunctionDef | ast.AsyncFunctionDef


@dataclass(frozen=True)
class _Made:
    """An app or a router, known by the call that makes it."""

    file: str
    node: ast.Call
    app: bool


@dataclass(frozen=True)
class _Text:
    """A part of an address, and the lines of the settings whose defaults it holds."""

    text: str
    settings: tuple[tuple[str, int], ...] = ()

    def __add__(self, more: _Text) -> _Text:
        return _Text(f"{self.text}/{more.text}", tuple(dict.fromkeys((*self.settings, *more.settings))))


@dataclass(frozen=True)
class _Joined:
    parent: _Made | None  # None = not known
    prefix: _Text | None


_FOREIGN = "foreign"  # certainly neither an app nor a router of FastAPI


def _imports_fastapi(source: str) -> bool:
    return "fastapi" in source and any(
        line[:2] == ["from", "fastapi"] or line[:1] == ["import"] and any(
            before in ("import", ",") and name == "fastapi" for before, name in zip(line, line[1:]))
        for line in code_lines(source))


def _is_site(line: list[str]) -> bool:
    """`@router.get(..)`, `app.add_api_route(..)`"""
    called = line[line.index("(") - 2:][:2] if "(" in line[2:] else []
    return called[:1] == ["."] and called[1] in (_VERBS | {"api_route"} if line[0] == "@" else {"add_api_route"})


class FastApiRouteReader:
    name = "fastapi-routes"
    version = "1"
    side = "route"
    servers: tuple[str, ...] = ("python",)

    def __init__(self, servers: Servers | None = None) -> None:
        self._servers = servers

    def language(self, rel_path: str) -> str | None:
        return "python" if rel_path.endswith(".py") else None

    def count_sites(self, files: dict[str, str]) -> int:
        return sum(_is_site(line) for text in files.values() if _imports_fastapi(text) for line in code_lines(text))

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        if not any(_imports_fastapi(text) for text in files.values()):
            return ReadResult()
        return with_server(self._servers, repo, "python", files, lambda server: self._read(repo, files, config, server))

    @staticmethod
    def _read(repo: str, files: dict[str, str], config: MapConfig, server: LanguageServer | None) -> ReadResult:
        result, source = ReadResult(), _Source(server)
        for name, content in one_by_one(sorted(files.items())):
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", SyntaxWarning)
                    source.modules[name] = _Module(ast.parse(content))
            except (SyntaxError, ValueError, RecursionError):
                result.unread.append(Unread(repo, name, "parse_error: syntax error"))
        _Reading(repo, source, config, server, result).run()
        return result


def _called(call: ast.Call) -> ast.Attribute:
    assert isinstance(call.func, ast.Attribute)  # `read` hands on only calls written `x.name(...)`
    return call.func


def _argument(call: ast.Call, name: str, at: int | None = None) -> ast.expr | None:
    given = next((k.value for k in call.keywords if k.arg == name), None)
    return call.args[at] if given is None and at is not None and at < len(call.args) else given


def _named(node: ast.AST | None) -> str:
    return ast.unparse(node) if isinstance(node, (ast.Name, ast.Attribute)) else ""


def _functions(tree: ast.Module) -> Iterator[tuple[str, _Function]]:
    stack: list[tuple[ast.AST, tuple[str, ...]]] = [(tree, ())]
    while stack:
        node, names = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names = (*names, node.name)
            if not isinstance(node, ast.ClassDef):
                yield ".".join(names), node
        stack += [(part, names) for part in reversed(list(ast.iter_child_nodes(node)))]


class _Reading:
    def __init__(self, repo: str, source: _Source, config: MapConfig, server: LanguageServer | None, result: ReadResult) -> None:
        self.repo, self.source, self.config, self.result = repo, source, config.source(repo), result
        self.server = server
        self.root = self.config.prefix or ""
        self.joined: dict[_Made, list[_Joined]] = {}
        self.bodies: dict[int, _Scope | None] = {}  # class -> the scope of its body
        self.names = {id(node): (file, name) for file, module in source.modules.items() for name, node in _functions(module.tree)}

    def run(self) -> None:
        calls = [(file, node) for file, module in self.source.modules.items()
                 for node in ast.walk(module.tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)]
        for file, call in calls:
            if _called(call).attr in ("include_router", "mount"):
                self._join(file, call)
        for file, module in self.source.modules.items():
            for name, function in _functions(module.tree):
                for mark in function.decorator_list:
                    if isinstance(mark, ast.Call) and isinstance(mark.func, ast.Attribute) and mark.func.attr in _VERBS | _LISTED:
                        self._route(file, mark, (name, file, function))
        for file, call in calls:
            if _called(call).attr in _ADDED:
                self._route(file, call, self._handler(file, _argument(call, "endpoint", 1)))

    # which app or router an expression means

    def _file_of(self, importer: str, module: str) -> str | None:
        """The one file a module name can mean, seen from any folder above the importer."""
        if module.startswith("."):
            return self.source.file_of(importer, module)
        above, end = importer.split("/")[:-1], module.replace(".", "/")
        roots = {"/".join(above[:n]) for n in range(len(above) + 1)} | {"src"}
        found = {c for r in roots for c in (f"{r}/{end}.py".lstrip("/"), f"{r}/{end}/__init__.py".lstrip("/"))
                 if c in self.source.modules}
        return found.pop() if len(found) == 1 else None

    def _module(self, file: str, node: ast.AST) -> str | None:
        """The file that a name stands for, when it stands for a module."""
        if isinstance(node, ast.Name):
            bound = self.source.modules[file].look(node.id, node)
            if len(bound) != 1 or not isinstance(bound[0], _Import):
                return None
            one = bound[0]
            if not one.name:
                return self._file_of(file, one.module)
            return self._file_of(file, one.module + ("" if one.module.endswith(".") else ".") + one.name)
        if isinstance(node, ast.Attribute) and (dotted := self.source.dotted(file, node)):
            return self._file_of(file, dotted)
        return None

    def _meant(self, file: str, node: ast.AST, depth: int = 0) -> tuple[str, object] | None:
        """(file, what is bound there) of a name, followed through imports."""
        if depth > _DEPTH:
            return None
        if isinstance(node, ast.Attribute) and (there := self._module(file, node.value)) is not None:
            return self._top(there, node.attr, depth + 1)
        bound = self.source.bound(file, node)
        found = self._followed(file, bound[0], depth) if len(bound) == 1 else None
        return self._asked(file, node) if found is None and len(bound) < 2 else found

    def _asked(self, file: str, node: ast.AST) -> tuple[str, object] | None:
        """What the language server knows of a name that the imports do not lead to, as after `import *`."""
        if self.server is None or not isinstance(node, (ast.Name, ast.Attribute)):
            return None
        name = node.id if isinstance(node, ast.Name) else node.attr
        places = self.server.definition(file, (node.end_lineno or 1) - 1, (node.end_col_offset or 0) - len(name.encode("utf-8")))
        if len(places) != 1 or places[0].file not in self.source.modules:
            return None
        there = self.source.modules[places[0].file]
        given = there.scope_of[there.tree].names.get(name, [])
        one = given[0] if len(given) == 1 else None
        return (places[0].file, one) if isinstance(one, ast.AST) and getattr(one, "lineno", 0) == places[0].row + 1 else None

    def _top(self, file: str, name: str, depth: int) -> tuple[str, object] | None:
        module = self.source.modules[file]
        bound = module.scope_of[module.tree].names.get(name, [])
        return self._followed(file, bound[0], depth) if len(bound) == 1 else None

    def _followed(self, file: str, one: object, depth: int) -> tuple[str, object] | None:
        if not isinstance(one, _Import):
            return file, one
        if depth > _DEPTH or not one.name:
            return None
        there = self._file_of(file, one.module)
        if there is None:
            return (file, _FOREIGN) if one.module.split(".")[0] in _OTHERS else None
        return self._top(there, one.name, depth + 1)

    def _made(self, file: str, node: ast.AST | None, depth: int = 0) -> _Made | str | None:
        """The app or router; `_FOREIGN` for something else; None when it is not known."""
        if node is None or depth > _DEPTH:
            return None
        if isinstance(node, ast.Call):
            name = self.source.dotted(file, node.func)
            if name in _APPS | _ROUTERS:
                return _Made(file, node, name in _APPS)
            if name.split(".")[0] in _OTHERS:
                return _FOREIGN
            found = self._meant(file, node.func, depth + 1)
            if found is None or found[1] == _FOREIGN:
                return found and _FOREIGN
            if not isinstance(found[1], _Function):
                return None
            results = [n.value for n in ast.walk(found[1]) if isinstance(n, ast.Return)]
            return self._made(found[0], results[0], depth + 1) if len(results) == 1 else None
        if not isinstance(node, (ast.Name, ast.Attribute)):
            return None
        found = self._meant(file, node, depth + 1)
        if found is None:
            return None
        return self._made(found[0], found[1], depth + 1) if isinstance(found[1], ast.expr) else _FOREIGN if found[1] == _FOREIGN else None

    # how they are put together

    def _text(self, file: str, node: ast.expr | None) -> _Text | None:
        if node is None or isinstance(node, ast.Constant) and node.value is None:
            return _Text("")
        if isinstance(node, ast.Attribute) and (given := self._default(file, node)) is not None:
            return given
        if isinstance(node, ast.JoinedStr):
            parts = [self._text(file, p.value if isinstance(p, ast.FormattedValue) else p) for p in node.values]
            texts = [p for p in parts if p is not None]
            if len(texts) < len(parts):
                return None
            return _Text("".join(p.text for p in texts), tuple(dict.fromkeys(s for p in texts for s in p.settings)))
        if isinstance(node, (ast.Name, ast.Attribute)):
            found = self._meant(file, node)
            if found is None or not isinstance(value := found[1], ast.expr):
                return None
            file, node = found[0], value
        written = literal_text(self.source.value(file, node))
        return _Text(written) if written is not None else None

    def _default(self, file: str, node: ast.Attribute) -> _Text | None:
        """`settings.api_prefix`, when the class of `settings` gives the field a plain text."""
        cls = self._class_of(file, node.value)
        if cls is None or is_private(node.attr):
            return None
        family = [cls, *self._above(*cls)]
        given = [(f, c, v) for f, c in family if (v := self._field(f, c, node.attr))]
        if not given or len(given[0][2]) != 1:
            return None
        where, owner, (value,) = given[0]
        for other, module in self.source.modules.items():  # a class below may be the one in use, with a value of its own
            for one in ast.walk(module.tree):
                if isinstance(one, ast.ClassDef) and one is not owner and self._field(other, one, node.attr) \
                        and any(c is owner for _, c in self._above(other, one)):
                    return None
        if not isinstance(value, ast.Constant) or not isinstance(value.value, str) or is_private(node.attr, value.value):
            return None
        return _Text(value.value, ((where, value.lineno),))

    def _class_of(self, file: str, node: ast.AST, depth: int = 0) -> tuple[str, ast.ClassDef] | None:
        """The class of an object: of `Settings()`, or the one a function says it returns."""
        if depth > _DEPTH:
            return None
        if isinstance(node, ast.Call):
            found = self._meant(file, node.func)
            if found is not None and isinstance(found[1], _Function) and found[1].returns is not None:
                told = found[1].returns
                name = told.id if isinstance(told, ast.Name) else told.value if isinstance(told, ast.Constant) else None
                found = self._top(found[0], name, 0) if isinstance(name, str) else None
            return (found[0], found[1]) if found is not None and isinstance(found[1], ast.ClassDef) else None
        found = self._meant(file, node) if isinstance(node, (ast.Name, ast.Attribute)) else None
        return self._class_of(found[0], found[1], depth + 1) if found is not None and isinstance(found[1], ast.expr) else None

    def _above(self, file: str, cls: ast.ClassDef, depth: int = 0) -> list[tuple[str, ast.ClassDef]]:
        found = []
        for base in cls.bases if depth < _DEPTH else ():
            one = self._meant(file, base)
            if one is not None and isinstance(one[1], ast.ClassDef) and one[1] is not cls:
                found += [(one[0], one[1]), *self._above(one[0], one[1], depth + 1)]
        return found

    def _field(self, file: str, cls: ast.ClassDef, name: str) -> list[object]:
        own = self.bodies.get(id(cls))
        if own is None:
            own = next((s for s in self.source.modules[file].scope_of.values() if s.node is cls), None)
            self.bodies[id(cls)] = own
        return own.names.get(name, []) if own is not None else []

    def _join(self, file: str, call: ast.Call) -> None:
        mount = _called(call).attr == "mount"
        child = self._made(file, _argument(call, "app" if mount else "router", 1 if mount else 0))
        parent = self._made(file, _called(call).value)
        if isinstance(parent, str) or isinstance(child, str) or child is None and mount:  # a str is `_FOREIGN`
            return
        if child is None:
            self._gap("unknown_router", file, call, detail=_named(_argument(call, "router", 0)))
            return
        prefix = self._text(file, _argument(call, "path", 0) if mount else _argument(call, "prefix"))
        self.joined.setdefault(child, []).append(_Joined(parent, prefix))

    def _fronts(self, made: _Made, seen: tuple[_Made, ...] = ()) -> set[_Text | None]:
        """Every address under which an app or router answers; None for one that is not known."""
        own = _Text("") if made.app else self._text(made.file, _argument(made.node, "prefix"))
        if own is None or made in seen or len(seen) > _DEPTH:
            return {None}
        declared = self.config.file_prefixes.get(made.file)
        if declared is not None and not made.app:
            return {_Text(declared) + own}
        joined = self.joined.get(made, [])
        if not joined:
            return {_Text(self.root) if made.app else None}
        found: set[_Text | None] = set()
        for one in joined:
            above = self._fronts(one.parent, (*seen, made)) if one.parent is not None else {None}
            found |= {None if a is None or one.prefix is None else a + one.prefix + own for a in above}
        return found

    # routes

    def _handler(self, file: str, node: ast.expr | None) -> tuple[str, str, _Function] | None:
        found = self._meant(file, node) if isinstance(node, (ast.Name, ast.Attribute)) else None
        if found is None or not isinstance(found[1], _Function):
            return None
        where, name = self.names[id(found[1])]
        return name, where, found[1]

    def _route(self, file: str, call: ast.Call, handler: tuple[str, str, _Function] | None) -> None:
        made = self._made(file, _called(call).value)
        if isinstance(made, str):  # `_FOREIGN`
            return
        verbs = self._verbs(file, call)
        first = verbs[0] if len(verbs) == 1 else ""
        if made is None:
            # Other libraries have `.get(...)` marks too, so only an address makes this one of ours.
            if (text := self._text(file, _argument(call, "path", 0))) is not None and text.text.startswith("/"):
                self._gap("unknown_router", file, call, first, text.text, _named(_called(call).value))
            return
        given = _argument(call, "path", 0)
        text = self._text(file, given)
        if text is None:
            self._gap("path_not_literal", file, call, first, detail=_named(given))
            return
        if not verbs:
            self._gap("verb_not_literal", file, call, path=text.text)
            return
        if handler is None:
            self._gap("handler_unresolved", file, call, first, text.text, _named(_argument(call, "endpoint", 1)))
            return
        name, where, function = handler
        lines: Lines = (function.lineno, function.end_lineno or function.lineno)
        for front in sorted(self._fronts(made), key=str):
            whole = front + text if front is not None else None
            path = _segments(whole.text) if whole is not None else None
            if whole is None or path is None:
                self._gap("unmapped_route_prefix" if front is None else "path_parameter_not_one_part", file, call, first, text.text, name)
                continue
            for verb in verbs:
                route = Route(self.repo, file, call.lineno, verb, path, name, ordered=True,
                              lines=(call.lineno, call.end_lineno or call.lineno), handler_file=where, handler_lines=lines,
                              environment=DEFAULT_ENVIRONMENT if whole.settings else "", settings=whole.settings)
                if route not in self.result.routes:
                    self.result.routes.append(route)

    def _verbs(self, file: str, call: ast.Call) -> list[str]:
        if _called(call).attr in _VERBS:
            return [_called(call).attr.upper()]
        given = _argument(call, "methods")
        if given is None:
            return ["GET"]
        if not isinstance(given, (ast.List, ast.Tuple, ast.Set)):
            return []
        found = [self._text(file, one) for one in given.elts]
        return sorted({v.text.upper() for v in found if v}) if all(v is not None and v.text for v in found) else []

    def _gap(self, reason: str, file: str, call: ast.Call, verb: str = "", path: str = "", detail: str = "") -> None:
        gap = Gap("route", reason, self.repo, file, call.lineno, verb, path, detail, line_end=call.end_lineno or call.lineno)
        if gap not in self.result.gaps:
            self.result.gaps.append(gap)


def _is_parameter(segment: str) -> bool:
    """`{id}`, `{id:int}`"""
    name, colon, kind = segment[1:-1].partition(":")
    return segment[:1] + segment[-1:] == "{}" and is_word(name) and (not colon or kind in _CONVERTERS)


def _segments(text: str) -> Path | None:
    """None when a parameter takes several parts of an address, or only a piece of one."""
    found = tuple(PARAM if _is_parameter(s) else s for s in split_path(text))
    return None if any(s != PARAM and ("{" in s or "}" in s) for s in found) else found
