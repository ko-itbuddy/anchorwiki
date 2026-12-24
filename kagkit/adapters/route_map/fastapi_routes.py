"""API paths of a FastAPI service.

A path is put together from the app, every router on the way and the function itself. A router that
no app takes in, or a part that is not a plain text, gives a gap and never a shorter path.
"""

from __future__ import annotations

import ast
import re
import warnings
from collections.abc import Iterator
from dataclasses import dataclass

from kagkit.adapters.route_map.backend import with_server
from kagkit.adapters.route_map.python_clients import _Import, _Module, _Source
from kagkit.adapters.route_map.ts_values import literal_text
from kagkit.domain.route_map import PARAM, Gap, Lines, MapConfig, Path, Route, Unread, split_path
from kagkit.ports.lsp import LanguageServer, Servers
from kagkit.ports.route_map import ReadResult

_APPS = frozenset({"fastapi.FastAPI", "fastapi.applications.FastAPI"})
_ROUTERS = frozenset({"fastapi.APIRouter", "fastapi.routing.APIRouter"})
_VERBS = frozenset({"get", "post", "put", "patch", "delete", "head", "options"})
_LISTED = frozenset({"api_route", "route"})  # the verbs stand in `methods`
_ADDED = frozenset({"add_api_route", "add_route"})
_SITE = re.compile(r"^[ \t]*@\w[\w.]*\.(?:get|post|put|patch|delete|head|options|api_route)\(|^[ \t]*\w[\w.]*\.add_api_route\(", re.M)
_IMPORTS = re.compile(r"^[ \t]*(?:from|import)[ \t]+fastapi\b", re.M)
# Libraries whose marks look the same, `@web.get("/x")`; a router of any other library is one we do not know.
_OTHERS = frozenset({"flask", "quart", "sanic", "aiohttp", "bottle"})
_PARAMETER = re.compile(r"\{\w+(?::(?:str|int|float|uuid))?\}")
_DEPTH = 12
_Function = ast.FunctionDef | ast.AsyncFunctionDef


@dataclass(frozen=True)
class _Made:
    """An app or a router, known by the call that makes it."""

    file: str
    node: ast.Call
    app: bool


@dataclass(frozen=True)
class _Joined:
    parent: _Made | None  # None = not known
    prefix: str | None


_FOREIGN = "foreign"  # certainly neither an app nor a router of FastAPI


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
        return sum(len(_SITE.findall(text)) for text in files.values() if _IMPORTS.search(text))

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        if not any(_IMPORTS.search(text) for text in files.values()):
            return ReadResult()
        return with_server(self._servers, repo, "python", files, lambda server: self._read(repo, files, config, server))

    @staticmethod
    def _read(repo: str, files: dict[str, str], config: MapConfig, server: LanguageServer | None) -> ReadResult:
        result, source = ReadResult(), _Source(server)
        for name, content in sorted(files.items()):
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", SyntaxWarning)
                    source.modules[name] = _Module(ast.parse(content))
            except (SyntaxError, ValueError, RecursionError):
                result.unread.append(Unread(repo, name, "parse_error: syntax error"))
        _Reading(repo, source, config, server, result).run()
        return result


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
        self.names = {id(node): (file, name) for file, module in source.modules.items() for name, node in _functions(module.tree)}

    def run(self) -> None:
        calls = [(file, node) for file, module in self.source.modules.items()
                 for node in ast.walk(module.tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)]
        for file, call in calls:
            if call.func.attr in ("include_router", "mount"):
                self._join(file, call)
        for file, module in self.source.modules.items():
            for name, function in _functions(module.tree):
                for mark in function.decorator_list:
                    if isinstance(mark, ast.Call) and isinstance(mark.func, ast.Attribute) and mark.func.attr in _VERBS | _LISTED:
                        self._route(file, mark, (name, file, function))
        for file, call in calls:
            if call.func.attr in _ADDED:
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
        return (places[0].file, one) if isinstance(one, ast.AST) and one.lineno == places[0].row + 1 else None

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

    def _text(self, file: str, node: ast.expr | None) -> str | None:
        if node is None or isinstance(node, ast.Constant) and node.value is None:
            return ""
        if isinstance(node, (ast.Name, ast.Attribute)):
            found = self._meant(file, node)
            if found is None or not isinstance(found[1], ast.expr):
                return None
            file, node = found
        return literal_text(self.source.value(file, node))

    def _join(self, file: str, call: ast.Call) -> None:
        mount = call.func.attr == "mount"
        child = self._made(file, _argument(call, "app" if mount else "router", 1 if mount else 0))
        parent = self._made(file, call.func.value)
        if parent == _FOREIGN or child == _FOREIGN or child is None and mount:
            return
        if child is None:
            self._gap("unknown_router", file, call, detail=_named(_argument(call, "router", 0)))
            return
        prefix = self._text(file, _argument(call, "path", 0) if mount else _argument(call, "prefix"))
        self.joined.setdefault(child, []).append(_Joined(parent, prefix))

    def _fronts(self, made: _Made, seen: tuple[_Made, ...] = ()) -> set[str | None]:
        """Every address under which an app or router answers; None for one that is not known."""
        own = "" if made.app else self._text(made.file, _argument(made.node, "prefix"))
        if own is None or made in seen or len(seen) > _DEPTH:
            return {None}
        declared = self.config.file_prefixes.get(made.file)
        if declared is not None and not made.app:
            return {f"{declared}/{own}"}
        joined = self.joined.get(made, [])
        if not joined:
            return {self.root if made.app else None}
        found: set[str | None] = set()
        for one in joined:
            above = self._fronts(one.parent, (*seen, made)) if one.parent is not None else {None}
            found |= {None if a is None or one.prefix is None else f"{a}/{one.prefix}/{own}" for a in above}
        return found

    # routes

    def _handler(self, file: str, node: ast.expr | None) -> tuple[str, str, _Function] | None:
        found = self._meant(file, node) if isinstance(node, (ast.Name, ast.Attribute)) else None
        if found is None or not isinstance(found[1], _Function):
            return None
        where, name = self.names[id(found[1])]
        return name, where, found[1]

    def _route(self, file: str, call: ast.Call, handler: tuple[str, str, _Function] | None) -> None:
        made = self._made(file, call.func.value)
        if made == _FOREIGN:
            return
        verbs = self._verbs(file, call)
        first = verbs[0] if len(verbs) == 1 else ""
        if made is None:
            # Other libraries have `.get(...)` marks too, so only an address makes this one of ours.
            if (text := self._text(file, _argument(call, "path", 0))) is not None and text.startswith("/"):
                self._gap("unknown_router", file, call, first, text, _named(call.func.value))
            return
        given = _argument(call, "path", 0)
        text = self._text(file, given)
        if text is None:
            self._gap("path_not_literal", file, call, first, detail=_named(given))
            return
        if not verbs:
            self._gap("verb_not_literal", file, call, path=text)
            return
        if handler is None:
            self._gap("handler_unresolved", file, call, first, text, _named(_argument(call, "endpoint", 1)))
            return
        name, where, function = handler
        lines: Lines = (function.lineno, function.end_lineno or function.lineno)
        for front in sorted(self._fronts(made), key=str):
            path = _segments(f"{front}/{text}") if front is not None else None
            if front is None or path is None:
                self._gap("unmapped_route_prefix" if front is None else "path_parameter_not_one_part", file, call, first, text, name)
                continue
            for verb in verbs:
                route = Route(self.repo, file, call.lineno, verb, path, name, ordered=True,
                              lines=(call.lineno, call.end_lineno or call.lineno), handler_file=where, handler_lines=lines)
                if route not in self.result.routes:
                    self.result.routes.append(route)

    def _verbs(self, file: str, call: ast.Call) -> list[str]:
        if call.func.attr in _VERBS:
            return [call.func.attr.upper()]
        given = _argument(call, "methods")
        if given is None:
            return ["GET"]
        if not isinstance(given, (ast.List, ast.Tuple, ast.Set)):
            return []
        found = [self._text(file, one) for one in given.elts]
        return sorted({v.upper() for v in found if v}) if all(found) else []

    def _gap(self, reason: str, file: str, call: ast.Call, verb: str = "", path: str = "", detail: str = "") -> None:
        gap = Gap("route", reason, self.repo, file, call.lineno, verb, path, detail, line_end=call.end_lineno or call.lineno)
        if gap not in self.result.gaps:
            self.result.gaps.append(gap)


def _segments(text: str) -> Path | None:
    """None when a parameter takes several parts of an address, or only a piece of one."""
    found = tuple(PARAM if _PARAMETER.fullmatch(s) else s for s in split_path(text))
    return None if any(s != PARAM and ("{" in s or "}" in s) for s in found) else found
