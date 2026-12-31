"""API paths of a NestJS service.

An address is put together from the global prefix, the version, the path given to a module, the
controller and the method. Only controllers that the app reaches through its modules are served; every
other one, and every part that is not a plain text, gives a gap and never a shorter path.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

from gungye_wiki.adapters.route_map.backend import with_server
from gungye_wiki.adapters.route_map.colon_address import colon_segments
from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, grammar_version, lines, named, recover_ts, parse_loosely, required, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_calls import Project, Ref, TsCallReader, _arguments, _function, _unwrap, grammar_of
from gungye_wiki.adapters.route_map.ts_values import literal_text
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.route_map import ANY_VERB, Gap, MapConfig, Path, Route, Unread, split_path
from gungye_wiki.domain.signs import is_word
from gungye_wiki.ports.lsp import LanguageServer, Servers
from gungye_wiki.ports.route_map import ReadResult

READS = {"npm": ("@nestjs/common",)}  # the libraries it reads, as adapters/libraries/known.toml names them

_COMMON, _CORE = "@nestjs/common", "@nestjs/core"
_VERBS = {**{v.capitalize(): v.upper() for v in "get post put patch delete head options".split()}, "All": ANY_VERB, "Sse": "GET"}
_CLASSES = ("class_declaration", "abstract_class_declaration", "class")
_DEPTH = 12
NEUTRAL = ""  # a version that adds nothing to the address


class _Unsure(Exception):
    """A part of an address is not certain; the text is the reason code."""


@dataclass(frozen=True)
class _Excluded:
    path: Path
    more: bool  # everything below it too
    verb: str


@dataclass
class _App:
    root: Ref | None
    prefix: str | None = ""
    excluded: list[_Excluded] = field(default_factory=list)
    versioned: str | None = None  # what stands before a version; None = addresses hold no version
    default: tuple[str, ...] = ()
    problem: str = ""


@dataclass(frozen=True)
class _Served:
    """A controller where one app serves it."""

    app: _App
    front: str | None  # path given to its module; None = not known


def _is_site(node: Node) -> bool:
    """`@Get(..)`"""
    call = named(node)[0] if node.type == "decorator" and named(node) else None
    return call is not None and call.type == "call_expression" and text(child(call, "function")) in _VERBS


def _above_wildcard(written: str) -> str:
    """`orders` of `orders/*`, `orders/*rest`, `orders/{*rest}`, `orders{/*rest}` and `orders/(.*)`."""
    if written.endswith("(.*)"):
        return written.removesuffix("(.*)").removesuffix("/")
    front, star, name = written.removesuffix("}").rpartition("*")
    return front.removesuffix("/").removesuffix("{").removesuffix("/") if star and (not name or is_word(name)) else written


class NestRouteReader:
    name = "nest-routes"
    version = f"2+{grammar_version('tree-sitter-typescript')}"
    side = "route"
    servers: tuple[str, ...] = ("typescript",)

    def __init__(self, servers: Servers | None = None) -> None:
        self._servers = servers
        self._wanted = TsCallReader(servers)

    def language(self, rel_path: str) -> str | None:
        return None if rel_path.endswith(".vue") else self._wanted.language(rel_path)

    def count_sites(self, files: dict[str, str]) -> int:
        return sum(
            _is_site(node) for name, source in files.items() if _COMMON in source and not name.endswith(".json")
            for node in walk(parse_loosely(grammar_of(name), source.encode("utf-8"))))

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        if not any(_COMMON in source for name, source in files.items() if not name.endswith(".json")):
            return ReadResult()
        return with_server(self._servers, repo, "typescript", files, lambda server: self._read(repo, files, config, server))

    @staticmethod
    def _read(repo: str, files: dict[str, str], config: MapConfig, server: LanguageServer | None) -> ReadResult:
        result, project = ReadResult(), Project(server)
        for name, source in one_by_one(sorted(files.items())):
            if name.endswith(".json"):
                continue
            try:
                root, broken = recover_ts("typescript" if name.endswith((".ts", ".mts", ".cts")) else "tsx", source)
                project.load(name, root)
                result.unread.extend(Unread(repo, name, "parse_error: syntax error", span) for span in broken)
            except ParseFailed as error:
                result.unread.append(Unread(repo, name, f"parse_error: {error}"))
        _Reading(repo, project, config, result).run()
        return result


def _marks(node: Node) -> list[Node]:
    """The decorators of a class or a method; they stand before it, or in the `export` around it."""
    found = [c for c in node.children if c.type == "decorator"]
    holder = node.parent
    before: list[Node] = []
    for one in holder.children if holder is not None else ():
        if one.start_byte == node.start_byte and one.type == node.type:
            break
        if one.type == "decorator":
            before.append(one)
        elif one.is_named and one.type != "comment":
            before = []
    return [*before, *found]


class _Reading:
    def __init__(self, repo: str, project: Project, config: MapConfig, result: ReadResult) -> None:
        self.repo, self.project, self.config, self.result = repo, project, config.source(repo), result
        self.served: dict[tuple[str, int, int], list[_Served]] = {}

    def run(self) -> None:
        nodes = [m.root.at(n) for m in self.project.modules.values() for n in walk(m.root.node)]
        calls = [r for r in nodes if r.node.type == "call_expression"]
        for app in self._apps(calls):
            self._reach(app)
        for cls in nodes:
            if cls.node.type in _CLASSES and (mark := self._mark(cls, "Controller")) is not None:
                self._controller(cls, mark)

    # what a name or an expression means

    def _from(self, at: Ref, node: Node | None, module: str) -> str:
        """The name that a library exports, when `node` stands for one of its names."""
        if node is None or node.type != "identifier":
            return ""
        found = self.project.lookup(text(node), at.at(node))
        return found.name if found is not None and found.kind == "import" and found.source == module else ""

    def _mark(self, at: Ref, name: str) -> Ref | None:
        """The call `Name(...)` of a decorator of this class or method."""
        for mark in _marks(at.node):
            call = named(mark)[0]
            if call.type == "call_expression" and self._from(at, _function(call), _COMMON) == name:
                return at.at(call)
        return None

    def _text(self, at: Ref) -> str:
        value = literal_text(self.project.value(at))
        if value is None:
            raise _Unsure("path_not_literal")
        return value

    def _texts(self, at: Ref | None) -> list[str]:
        """One text or a list of them; nothing written is the empty path."""
        if at is None:
            return [""]
        items = self._items(at)
        return [self._text(i) for i in items] if items is not None else [self._text(at)]

    def _items(self, at: Ref, depth: int = 0) -> list[Ref] | None:
        """The members of a list, also of one that has a name; None when it is not a plain list."""
        node = _unwrap(at.node)
        if depth > _DEPTH:
            return None
        if node.type == "identifier":
            found = self.project.resolve(text(node), at.at(node))
            return self._items(found.ref, depth + 1) if found and found.kind == "var" and found.ref else None
        if node.type != "array":
            return None
        items: list[Ref] = []
        for one in named(node):
            if one.type == "spread_element":
                inside = self._items(at.at(named(one)[0]), depth + 1)
                if inside is None:
                    return None
                items += inside
            else:
                items.append(at.at(one))
        return items

    def _options(self, at: Ref | None) -> dict[str, Ref]:
        literal = self.project.object_literal(at) if at is not None else None
        if literal is None:
            raise _Unsure("options_not_literal")
        entries, spreads = self.project.entries(literal)
        if spreads:
            raise _Unsure("options_not_literal")
        return entries

    @staticmethod
    def _argument(call: Ref, at: int) -> Ref | None:
        given = _arguments(call.node)
        return call.at(given[at]) if at < len(given) else None

    def _class(self, at: Ref) -> Ref | None:
        """The class of `X`, `X.forRoot(..)` and `forwardRef(() => X)`."""
        node = _unwrap(at.node)
        if node.type == "call_expression":
            function = _unwrap(required(node, "function"))
            if self._from(at, function, _COMMON) == "forwardRef" and _arguments(node):
                body = child(_arguments(node)[0], "body")
                return self._class(at.at(body)) if body is not None else None
            return self._class(at.at(child(function, "object"))) if function.type == "member_expression" else None
        return self.project.class_named(text(node), at.at(node)) if node.type == "identifier" else None

    # apps

    def _apps(self, calls: list[Ref]) -> list[_App]:
        apps: list[tuple[_App, Ref]] = []
        settings: list[tuple[str, Ref]] = []
        for call in calls:
            function = _function(call.node)
            if function is None or function.type != "member_expression":
                continue
            method, holder = text(child(function, "property")), child(function, "object")
            if method == "create" and self._from(call, holder, _CORE) == "NestFactory":
                root = self._argument(call, 0)
                apps.append((_App(self._class(root) if root is not None else None), call))
            elif method in ("setGlobalPrefix", "enableVersioning"):
                settings.append((method, call))
        done: dict[tuple[int, str], int] = {}
        for method, call in settings:
            if self._of_another_app(call, apps):
                continue
            app = self._app_of(call, apps)
            if app is None:
                for one, _ in apps:  # it may be the app of any of them
                    one.problem = "unmapped_route_prefix"
                continue
            done[id(app), method] = done.get((id(app), method), 0) + 1
            try:
                if done[id(app), method] > 1:
                    raise _Unsure("unmapped_route_prefix")
                self._prefixed(app, call) if method == "setGlobalPrefix" else self._versioned(app, call)
            except _Unsure:
                app.problem = "unmapped_route_prefix"
        return [app for app, _ in apps]

    def _of_another_app(self, call: Ref, apps: list[tuple[_App, Ref]]) -> bool:
        """An app made in a way that is not read, as in compiled files that lie beside the source."""
        holder = required(_unwrap(required(call.node, "function")), "object")
        found = self.project.lookup(text(holder), call.at(holder)) if holder.type == "identifier" else None
        return found is not None and found.ref is not None and found.kind == "var" \
            and "NestFactory" in text(found.ref.node) and not any(
                call.file == made.file and found.ref.node.start_byte <= made.node.start_byte < found.ref.node.end_byte for _, made in apps)

    def _app_of(self, call: Ref, apps: list[tuple[_App, Ref]]) -> _App | None:
        holder = required(_unwrap(required(call.node, "function")), "object")
        found = self.project.lookup(text(holder), call.at(holder)) if holder.type == "identifier" else None
        if found is not None and found.ref is not None:
            value = _unwrap(found.ref.node)
            for app, made in apps:
                if (found.ref.file, value.start_byte, value.end_byte) == made.ident:
                    return app
        return apps[0][0] if len(apps) == 1 else None

    def _prefixed(self, app: _App, call: Ref) -> None:
        app.prefix = self._text(call.at(_arguments(call.node)[0]))
        if (options := self._argument(call, 1)) is None:
            return
        listed = self._options(options).get("exclude")
        for one in (self._items(listed) or [listed]) if listed is not None else ():
            verb = ANY_VERB
            if self.project.object_literal(one) is not None:
                entry = self._options(one)
                if (given := entry.get("path")) is None:
                    raise _Unsure("options_not_literal")
                one = given
                if (method := entry.get("method")) is not None:
                    verb = text(method.node).rpartition(".")[2].replace("ALL", ANY_VERB)
            written = self._text(one)
            front = _above_wildcard(written)
            path = colon_segments(front)
            if path is None:
                raise _Unsure("options_not_literal")
            app.excluded.append(_Excluded(path, front != written, verb))

    def _versioned(self, app: _App, call: Ref) -> None:
        given = self._argument(call, 0)
        options = self._options(given) if given is not None else {}
        kind = text(options["type"].node).rpartition(".")[2] if "type" in options else "URI"
        if kind not in ("URI", "HEADER", "MEDIA_TYPE", "CUSTOM"):
            raise _Unsure("options_not_literal")
        if kind != "URI":
            return
        before = options.get("prefix")
        app.versioned = "v" if before is None else "" if text(before.node) == "false" else self._text(before)
        if "defaultVersion" in options:
            app.default = self._versions(options["defaultVersion"])

    def _versions(self, at: Ref) -> tuple[str, ...]:
        items = self._items(at)
        return tuple(NEUTRAL if self._from(i, _unwrap(i.node), _COMMON) == "VERSION_NEUTRAL" else self._text(i)
                     for i in (items if items is not None else [at]))

    # modules

    def _reach(self, app: _App) -> None:
        """Find the controllers that the modules of an app name."""
        pending, seen = [app.root] if app.root is not None else [], set()
        fronts: dict[tuple[str, int, int], str | None] = {}
        found: list[tuple[Ref, Ref]] = []
        while pending:
            module = pending.pop()
            if module.ident in seen:
                continue
            seen.add(module.ident)
            mark = self._mark(module, "Module")
            first = self._argument(mark, 0) if mark is not None else None
            literal = self.project.object_literal(first) if first is not None else None
            if literal is None:
                continue
            entries, _ = self.project.entries(literal)
            for one in self._listed(entries.get("imports")):
                node = _unwrap(one.node)
                holder = child(_function(node), "object") if node.type == "call_expression" else None
                if self._from(one, holder, _CORE) == "RouterModule":
                    self._router(app, one.at(node), fronts)
                elif (inner := self._class(one)) is not None:
                    pending.append(inner)
            found += [(module, c) for one in self._listed(entries.get("controllers")) if (c := self._class(one)) is not None]
        for module, controller in found:
            served = _Served(app, fronts.get(module.ident, ""))
            there = self.served.setdefault(controller.ident, [])
            if served not in there:
                there.append(served)

    def _listed(self, at: Ref | None) -> list[Ref]:
        """What can be read of a list; a controller behind the rest is reported as not registered."""
        if at is None:
            return []
        items = self._items(at)
        if items is not None:
            return items
        node = _unwrap(at.node)
        return [at.at(n) for n in named(node) if n.type != "spread_element"] if node.type == "array" else []

    def _router(self, app: _App, call: Ref, fronts: dict[tuple[str, int, int], str | None]) -> None:
        """`RouterModule.register([{ path, module, children }])`"""
        def visit(listed: Ref | None, above: str, depth: int) -> None:
            items = self._items(listed) if listed is not None else None
            if items is None or depth > _DEPTH:
                raise _Unsure("unmapped_route_prefix")
            inner: Ref | None
            below: Ref | None
            for one in items:
                if self.project.object_literal(one) is None:
                    inner, front, below = one, above, None
                else:
                    entry = self._options(one)
                    front = f"{above}/{self._text(entry['path'])}" if "path" in entry else above
                    inner, below = entry.get("module"), entry.get("children")
                if inner is not None:
                    if (cls := self._class(inner)) is None:
                        raise _Unsure("unmapped_route_prefix")
                    fronts[cls.ident] = front
                if below is not None:
                    visit(below, front, depth + 1)

        try:
            visit(self._argument(call, 0), "", 0)
        except _Unsure:
            app.problem = "unmapped_route_prefix"

    # controllers

    def _methods(self, cls: Ref) -> Iterator[Ref]:
        """Its methods and those of the classes above it that it does not write again."""
        names: set[str] = set()
        for _ in range(_DEPTH):
            own = [n for n in named(child(cls.node, "body")) if n.type == "method_definition"]
            for method in own:
                if text(child(method, "name")) not in names:
                    yield cls.at(method)
            names |= {text(child(m, "name")) for m in own}
            above = next((n for c in cls.node.children if c.type == "class_heritage" for n in walk(c) if n.type == "extends_clause"), None)
            value = child(above, "value") if above is not None else None
            parent = self.project.class_named(text(value), cls.at(value)) if value is not None and value.type == "identifier" else None
            if parent is None:
                return
            cls = parent

    def _controller(self, cls: Ref, mark: Ref) -> None:
        fronts: list[str] = [""]
        version: tuple[str, ...] | None = None
        problem = ""
        try:
            given = self._argument(mark, 0)
            if given is not None and self.project.object_literal(given) is not None:
                options = self._options(given)
                fronts = self._texts(options.get("path"))
                version = self._versions(options["version"]) if "version" in options else None
            else:
                fronts = self._texts(given)
        except _Unsure as error:
            problem = str(error)
        for method in self._methods(cls):
            for one in _marks(method.node):
                call = named(one)[0]
                name = self._from(method, _function(call), _COMMON) if call.type == "call_expression" else ""
                if name in _VERBS:
                    self._route(cls, method, method.at(call), _VERBS[name], fronts, version, problem)
                elif not name and call.type == "call_expression" and self._hides_a_route(method.at(call)):
                    self._gap("unknown_decorator", cls, method, call, "")

    def _hides_a_route(self, call: Ref) -> bool:
        """Whether a decorator of this repository has a mark such as `Get()` inside."""
        function = self.project.function_of(call.at(_function(call.node)))
        return function is not None and any(
            n.type == "call_expression" and self._from(function, _function(n), _COMMON) in _VERBS for n in walk(function.node))

    def _route(
        self, cls: Ref, method: Ref, call: Ref, verb: str, fronts: list[str], version: tuple[str, ...] | None, problem: str
    ) -> None:
        try:
            if problem:
                raise _Unsure(problem)
            ends = self._texts(self._argument(call, 0))
            own = self._mark(method, "Version")
            if own is not None and (given := self._argument(own, 0)) is not None:
                version = self._versions(given)
        except _Unsure as error:
            self._gap(str(error), cls, method, call.node, verb)
            return
        declared = self.config.file_prefixes.get(cls.file)
        served = self.served.get(cls.ident, []) if declared is None else [_Served(_App(None, declared), "")]
        if not served:
            self._gap("controller_not_registered", cls, method, call.node, verb)
        name = f"{text(child(cls.node, 'name'))}.{text(child(method.node, 'name'))}"
        if method.node.parent.parent.start_byte != cls.node.start_byte or method.file != cls.file:
            name = f"{text(child(method.node.parent.parent, 'name'))}.{text(child(method.node, 'name'))}"
        for one in served:
            for front in fronts:
                for end in ends:
                    try:
                        paths = self._paths(one, f"{front}/{end}", verb, version)
                    except _Unsure as error:
                        self._gap(str(error), cls, method, call.node, verb)
                        continue
                    for path in paths:
                        route = Route(self.repo, method.file, lines(call.node)[0], verb, path, name, ordered=True,
                                      lines=lines(call.node), handler_file=method.file, handler_lines=lines(method.node))
                        if route not in self.result.routes:
                            self.result.routes.append(route)

    def _paths(self, served: _Served, rest: str, verb: str, version: tuple[str, ...] | None) -> list[Path]:
        app = served.app
        if app.problem or served.front is None:
            raise _Unsure(app.problem or "unmapped_route_prefix")
        path = colon_segments(f"{served.front}/{rest}")
        if path is None:
            raise _Unsure("path_parameter_not_one_part")
        versions = (version if version is not None else app.default or (NEUTRAL,)) if app.versioned is not None else (NEUTRAL,)
        prefix = split_path(self.config.prefix if self.config.prefix is not None else app.prefix or "")
        if any(e.verb in (verb, ANY_VERB) and (path[:len(e.path)] == e.path if e.more else path == e.path) for e in app.excluded):
            if versions != (NEUTRAL,):
                raise _Unsure("unmapped_route_prefix")
            prefix = ()
        return [prefix + ((f"{app.versioned}{v}",) if v != NEUTRAL else ()) + path for v in versions]

    def _gap(self, reason: str, cls: Ref, method: Ref, node: Node, verb: str) -> None:
        name = f"{text(child(cls.node, 'name'))}.{text(child(method.node, 'name'))}"
        first, last = lines(node)
        gap = Gap("route", reason, self.repo, method.file, first, verb, "", name, line_end=last)
        if gap not in self.result.gaps:
            self.result.gaps.append(gap)
