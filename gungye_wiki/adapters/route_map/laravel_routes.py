"""Laravel routes, with each route file's prefix read from providers and bootstrap code."""

from __future__ import annotations

import posixpath
from collections.abc import Iterator
from dataclasses import dataclass, field, replace

from gungye_wiki.adapters.route_map.backend import with_server
from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, grammar_version, line, lines, named, outermost, parse, parse_loosely, point, registration, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.domain.nameless import name_of, numbered
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.route_map import ANY_VERB, PARAM, Gap, Lines, MapConfig, Nameless, Prefix, Route, Unread, split_path
from gungye_wiki.domain.signs import is_word
from gungye_wiki.ports.lsp import LanguageServer, Servers
from gungye_wiki.ports.route_map import ReadResult

READS = {"php": ("Illuminate\\Support\\Facades\\Route",)}  # the libraries it reads, as adapters/libraries/known.toml names them

_VERBS = {"get": "GET", "post": "POST", "put": "PUT", "patch": "PATCH", "delete": "DELETE",
          "options": "OPTIONS", "any": ANY_VERB}
_BRANCHES = ("if_statement", "for_statement", "foreach_statement", "while_statement", "do_statement",
             "switch_statement", "try_statement", "match_expression", "conditional_expression")
_BODIES = ("anonymous_function", "anonymous_function_creation_expression", "arrow_function",
           "function_definition", "method_declaration")
_INCLUDES = ("require_expression", "require_once_expression", "include_expression",
             "include_once_expression")
# Chain links that change neither the path nor the handler.
_NEUTRAL = frozenset(
    "middleware withoutMiddleware name as namespace domain where whereNumber whereAlpha whereIn "
    "whereUuid whereUlid whereAlphaNumeric can scopeBindings withoutScopedBindings missing "
    "withTrashed block defaults".split()
)
_IGNORED = frozenset("pattern patterns model bind current currentRouteName has is".split())
_RESOURCE = (
    ("index", "GET", ""), ("create", "GET", "create"), ("store", "POST", ""),
    ("show", "GET", PARAM), ("edit", "GET", PARAM + "/edit"), ("update", "PUT", PARAM),
    ("update", "PATCH", PARAM), ("destroy", "DELETE", PARAM),
)
_CONTROLLERS = "app/Http/Controllers"
_SITES = frozenset({*_VERBS, "match", "resource", "apiResource"})
_Link = tuple[str, list[Node], int]  # (method, arguments, line)


def _below(path: str, *folders: str) -> tuple[str, str] | None:
    """(the module in front, the path inside) of the first of these folders that `path` goes through."""
    whole = f"/{path}"
    found = [(whole.index(f"/{f}/"), f) for f in folders if f"/{f}/" in whole]
    if not found:
        return None
    at, folder = min(found)
    return f"{whole[:at]}/"[1:], whole[at + len(folder) + 2:]


def _is_route_file(path: str) -> bool:
    return path.endswith(".php") and _below(path, "routes") is not None


def _is_controller(path: str) -> bool:
    return path.endswith(".php") and _below(path, _CONTROLLERS) is not None


def _is_bootstrap(path: str) -> bool:
    folder, name = posixpath.split(f"/{path}")
    return folder.endswith("/bootstrap") and name == "app.php" or folder.endswith("/app/Providers") and name.endswith(".php")


def _is_site(node: Node) -> bool:
    """`Route::get(..)`, `$router->get(..)`"""
    if node.type == "scoped_call_expression":
        return text(child(node, "scope")) == "Route" and text(child(node, "name")) in _SITES
    return node.type == "member_call_expression" and text(child(node, "object")) == "$router" and text(child(node, "name")) in _SITES


@dataclass(frozen=True)
class _Context:
    prefix: str = ""
    controller: str = ""
    controller_class: str = ""  # as written, for the lookup of its file
    controller_node: Node = None  # its name, for the language server
    namespace: str | None = ""  # put before a handler written as text; None = it cannot be read
    broken: str = ""  # reason code that makes every route in this scope unreadable
    prefix_line: int = field(default=0, compare=False)  # where this file sets the prefix; 0 = it does not


class _Unreadable(Exception):
    pass


def _arguments(call: Node) -> list[Node]:
    holder = child(call, "arguments")
    if holder is None:
        return []
    return [named(a)[-1] if a.type == "argument" else a for a in named(holder)]


def _string(node: Node) -> str | None:
    if node.type not in ("string", "encapsed_string"):
        return None
    parts = named(node)
    if any(p.type not in ("string_content", "escape_sequence") for p in parts):
        return None
    return "".join(text(p) for p in parts)


def _literal(node: Node) -> str:
    value = _string(node)
    if value is None:
        is_named = node.type in ("name", "qualified_name", "class_constant_access_expression")
        raise _Unreadable("constant_reference" if is_named else "non_literal_path")
    return value


def _array(node: Node) -> list[list[Node]] | None:
    """Items of an array: [value] or [key, value]."""
    if node.type != "array_creation_expression":
        return None
    return [named(item) for item in named(node) if item.type == "array_element_initializer"]


def _strings(node: Node) -> list[str]:
    items = _array(node)
    return [_literal(node)] if items is None else [_literal(item[-1]) for item in items]


def _class_written(node: Node) -> str:
    """The name in front of `::class`, as written."""
    if node.type == "class_constant_access_expression":
        parts = named(node)
        if len(parts) == 2 and text(parts[1]) == "class":
            return text(parts[0])
    return ""


def _class_name(node: Node) -> str:
    """`Ns\\UserController::class` -> UserController."""
    return _class_written(node).rsplit("\\", 1)[-1]


class _Controllers:
    """Where the controller methods of the source are, by module and full class name."""

    def __init__(self, trees: dict[str, Node], server: LanguageServer | None = None) -> None:
        self.trees, self.server = trees, server
        self.found: dict[tuple[str, str], tuple[str, dict[str, Lines]]] = {}
        self.imports: dict[str, dict[str, str]] = {}  # file -> short name -> full name
        for name, tree in trees.items():
            space = next((text(child(n, "name")) for n in named(tree) if n.type == "namespace_definition"), "")
            if _is_route_file(name):
                self.imports[name] = dict(self._imports(tree))
            elif _is_controller(name) and (at := _below(name, _CONTROLLERS)) is not None:
                module = at[0]
                for node in named(tree):
                    if node.type == "class_declaration":
                        methods = {text(child(m, "name")): lines(m) for m in named(child(node, "body"))
                                   if m.type == "method_declaration"}
                        full = f"{space}\\{text(child(node, 'name'))}".lstrip("\\")
                        self.found[(module, full)] = (name, methods)

    @staticmethod
    def _imports(tree: Node) -> Iterator[tuple[str, str]]:
        for node in walk(tree):
            if node.type != "namespace_use_declaration":
                continue
            for clause in named(node):  # `use A\{B, C}` is a namespace_use_group and is not read
                parts = named(clause) if clause.type == "namespace_use_clause" else []
                if parts:
                    yield text(parts[-1]).rsplit("\\", 1)[-1], text(parts[0]).lstrip("\\")

    def locate(self, route_file: str, written: str, method: str) -> tuple[str, Lines]:
        """(file, lines) of the method; ("", (0, 0)) unless the class and method are both seen."""
        head, slash, rest = written.partition("\\")
        full = written.lstrip("\\") if not head else self.imports.get(route_file, {}).get(head, head) + slash + rest
        file, methods = self.found.get((_module_of(route_file), full), ("", {}))
        return (file, methods[method]) if method in methods else ("", (0, 0))


    def asked(self, file: str, name: Node, method: str, depth: int = 0) -> tuple[str, Lines] | None:
        """The method of the class the server says `name` is, as PHP looks it up: the class,
        its traits, its parent. None as soon as one of them is not in the source."""
        if self.server is None or depth > 10:
            return None
        places = self.server.definition(file, *name.start_point)
        if len(places) != 1 or places[0].file not in self.trees:
            return None
        found, place = places[0].file, places[0]
        label = self.trees[found].descendant_for_point_range(
            (place.row, place.column), (place.row, place.end_column))
        cls = label.parent if label is not None else None
        if cls is None or cls.type not in ("class_declaration", "trait_declaration"):
            return None
        members = named(child(cls, "body"))
        for member in members:
            if member.type == "method_declaration" and text(child(member, "name")).lower() == method.lower():
                return found, lines(member)
        above = [n for m in members if m.type == "use_declaration" for n in named(m) if n.type != "use_list"]
        parents = [n for m in named(cls) if m.type == "base_clause" for n in named(m)]
        for index, node in enumerate([*above, *parents]):
            last = named(node)[-1] if node.type == "qualified_name" else node
            if (result := self.asked(found, last, method, depth + 1)) is not None:
                return result
            if index < len(above) and not self._known(found, last):
                return None  # a trait that is not here may have the method
        return None

    def _known(self, file: str, name: Node) -> bool:
        return self.server is not None and any(p.file in self.trees for p in self.server.definition(file, *name.start_point))


def _class_node(node: Node, context: _Context) -> Node | None:
    """The name in the `X::class` that says which controller handles a route."""
    items = _array(node)
    if items is not None and len(items) == 2:
        node = items[0][-1]
    elif (action := _string(node)) is not None and "@" not in action:
        return context.controller_node
    if node.type != "class_constant_access_expression" or not text(node).endswith("::class"):
        return None
    first = named(node)[0]
    return named(first)[-1] if first.type == "qualified_name" else first


def _in_namespace(name: str, context: _Context) -> str:
    """Full name of a controller written as text, or "" when the group's namespace is unknown."""
    return "\\" + f"{context.namespace}\\{name}".strip("\\") if context.namespace is not None else ""


def _handler_class(node: Node, context: _Context) -> str:
    """The controller class as written; empty when it is neither a `::class` constant nor text."""
    items = _array(node)
    if items is not None and len(items) == 2:
        return _class_written(items[0][-1])
    value = _string(node)
    if value is not None and "@" in value:
        return _in_namespace(value.partition("@")[0], context)
    return _class_written(node) or (context.controller_class if value is not None and "@" not in value else "")


def _handler(node: Node, context: _Context) -> str:
    items = _array(node)
    if items is not None and len(items) == 2 and _class_name(items[0][-1]):
        return f"{_class_name(items[0][-1])}.{_string(items[1][-1]) or '?'}"
    if _class_name(node):
        return f"{_class_name(node)}.__invoke"
    if (value := _string(node)) is not None:
        value = value.rsplit("\\", 1)[-1]
        if "@" in value:
            return value.replace("@", ".")
        return f"{context.controller}.{value}" if context.controller else value
    return "closure" if node.type in _BODIES else "?"


def _variants(path: str) -> list[tuple[str, ...]]:
    """One path per optional parameter present or absent."""
    variants: list[tuple[str, ...]] = [()]
    for segment in split_path(path):
        name, colon, key = segment[1:-1].removesuffix("?").partition(":")  # `{order}`, `{order:number}`, `{order?}`
        parameter = segment[:1] + segment[-1:] == "{}" and is_word(name) and (not colon or is_word(key))
        if not parameter and any(c in segment for c in "{}"):
            raise _Unreadable("unsupported_pattern")
        if parameter and segment.endswith("?}"):
            variants += [(*v, PARAM) for v in variants]
        else:
            variants = [(*v, PARAM if parameter else segment) for v in variants]
    return variants


def _module_of(path: str) -> str:
    found = _below(path, "routes", "app/Providers", "bootstrap")
    return found[0] if found is not None else ""


def _file_named(node: Node, current: str) -> str | None:
    """Path of the file a `base_path(..)` or `__DIR__.'..'` expression names."""
    if node.type == "function_call_expression" and text(child(node, "function")) == "base_path":
        value = _string(_arguments(node)[0]) if _arguments(node) else None
        return posixpath.normpath(_module_of(current) + value.lstrip("/")) if value else None
    if node.type == "binary_expression":
        left, right = child(node, "left"), child(node, "right")
        value = _string(right)
        if text(left) == "__DIR__" and value:
            return posixpath.normpath(posixpath.dirname(current) + value)
    return None


def _is_route(scoped: Node) -> bool:
    return text(child(scoped, "scope")).rsplit("\\", 1)[-1] == "Route"


def _chain(node: Node) -> tuple[list[_Link], Node]:
    """Links of `Route::a(..)->b(..)`, innermost first, and the expression they start from."""
    chain: list[_Link] = []
    while node.type == "member_call_expression":
        chain.append((text(child(node, "name")), _arguments(node), line(child(node, "name"))))
        node = child(node, "object")
    if node.type == "scoped_call_expression" and _is_route(node):
        chain.append((text(child(node, "name")), _arguments(node), line(child(node, "name"))))
    return chain[::-1], node


class _Walker:
    """Walks one PHP file, collecting routes and the files it mounts under a prefix."""

    def __init__(self, repo: str, file: str, result: ReadResult | None,
                 mounts: list[tuple[str, _Context]], bootstrap: bool,
                 root: tuple[str, ...] = (), controllers: _Controllers | None = None) -> None:
        self.repo, self.file, self.result = repo, file, result
        self.root = root  # context path configured for the whole source
        self.mounts, self.bootstrap = mounts, bootstrap
        self.controllers = controllers or _Controllers({})

    def gap(self, reason: str, number: int, detail: str = "") -> None:
        if self.result is not None:
            self.result.gaps.append(Gap("route", reason, self.repo, self.file, number, "", "", detail))

    def walk(self, node: Node, context: _Context) -> None:
        kind = node.type
        if kind in ("member_call_expression", "scoped_call_expression"):
            chain, start = _chain(node)
            if start.type == "scoped_call_expression" and _is_route(start):
                return self.statement(node, chain, context)
            name = text(child(node, "name"))
            if name == "withRouting":
                self.with_routing(node, context)
            elif text(start) in ("$router", "$route", "$api", "$app") and name in (
                    *_VERBS, "match", "resource", "apiResource", "group") and not self.bootstrap:
                return self.gap("dynamic_registration", line(node), text(start))
        if kind in _INCLUDES:
            self.mount(named(node)[0], context, line(node))
        elif kind in _BRANCHES or (kind in _BODIES and not self.bootstrap):
            context = replace(context, broken=context.broken or "dynamic_registration")
        for part in named(node):
            self.walk(part, context)

    def mount(self, expression: Node, context: _Context, number: int) -> None:
        while expression.type == "parenthesized_expression":
            expression = named(expression)[0]
        target = _file_named(expression, self.file)
        if target is not None:
            self.mounted(target, context, number)
        elif context.prefix.strip("/") or self.bootstrap and "route" in text(expression).lower():
            self.gap("included_file_prefix", number)

    def mounted(self, target: str, context: _Context, number: int) -> None:
        self.mounts.append((target, context))
        prefix = context.prefix.strip("/")
        if prefix and not context.broken and self.result is not None:
            self.result.prefixes.append(Prefix(self.repo, f"/{prefix}", self.file, context.prefix_line or number))

    def with_routing(self, call: Node, context: _Context) -> None:
        """Laravel 11 `withRouting(web: .., api: .., apiPrefix: ..)`."""
        found: dict[str, Node] = {}
        holder = child(call, "arguments")
        for argument in named(holder):
            if (label := child(argument, "name")) is not None:
                found[text(label)] = named(argument)[-1]
        prefix, broken = "api", context.broken
        if "apiPrefix" in found:
            value = _string(found["apiPrefix"])
            prefix, broken = value or "", broken or ("" if value is not None else "non_literal_path")
        for label, scope in (("web", context), ("api", _Context(prefix, broken=broken))):
            if label in found:
                scope = replace(scope, prefix_line=line(found.get("apiPrefix", found[label])))
                items = _array(found[label])
                for expression in [found[label]] if items is None else [i[-1] for i in items]:
                    self.mount(expression, scope, line(call))

    def statement(self, node: Node, chain: list[_Link], context: _Context) -> None:
        names = [name for name, _, _ in chain]
        context = self.attributes(chain, context)
        if "group" in names:
            _, args, number = chain[names.index("group")]
            body = args[-1] if args else None
            if body is not None and body.type in _BODIES:
                self.walk(child(body, "body"), context)
            elif body is not None and (included := _file_named(body, self.file)):
                self.mounted(included, context, number)
            else:
                self.gap("dynamic_registration", number, "Route::group")
            return
        terminal = next((x for x in chain if x[0] not in _NEUTRAL | {"prefix", "controller"}), None)
        if terminal is None or terminal[0] in _IGNORED or self.bootstrap:
            for part in named(node):
                if self.bootstrap:
                    self.walk(part, context)
            return
        functions = [found for arg in terminal[1] for found in outermost(arg, _BODIES)]
        if self.result is not None:
            self.result.nameless += [Nameless(self.repo, self.file, *point(one), name_of(registration(node, one, _BODIES)), lines(one)) for one in functions]
        try:
            self.register(chain, terminal, context, tuple((self.file, *point(one)) for one in functions))
        except _Unreadable as reason:
            self.gap(str(reason), terminal[2], f"Route::{terminal[0]}")

    def attributes(self, chain: list[_Link], context: _Context) -> _Context:
        """Prefix and controller set by the chain (or by a group's attribute array)."""
        try:
            for name, args, _ in chain:
                if name == "prefix" and args:
                    context = replace(context, prefix=f"{context.prefix}/{_literal(args[0])}", prefix_line=line(args[0]))
                elif name == "controller" and args:
                    context = replace(context, controller=_class_name(args[0]),
                                      controller_class=_class_written(args[0]),
                                      controller_node=_class_node(args[0], context))
                elif name == "namespace" and args:
                    context = self.namespaced(context, args[0])
                elif name == "group" and len(args) > 1:
                    items = _array(args[0])
                    if items is None:
                        raise _Unreadable("non_literal_path")
                    for item in items:
                        if len(item) == 2 and _string(item[0]) == "prefix":
                            context = replace(context, prefix=f"{context.prefix}/{_literal(item[1])}",
                                              prefix_line=line(item[1]))
                        elif len(item) == 2 and _string(item[0]) == "namespace":
                            context = self.namespaced(context, item[1])
                        elif len(item) == 1:  # a spread may override the prefix
                            raise _Unreadable("non_literal_path")
        except _Unreadable as reason:
            return replace(context, broken=context.broken or str(reason))
        return context

    def namespaced(self, context: _Context, node: Node) -> _Context:
        value = _string(node)
        if value is None and text(node).startswith("$this->"):  # a property of the provider itself
            given = [_string(child(n, "default_value")) for n in walk(self.controllers.trees.get(self.file) or node)
                     if n.type == "property_element" and text(named(n)[0]) == "$" + text(node)[7:]
                     and child(n, "default_value") is not None]
            value = given[0] if len(given) == 1 else None
        joined = None if value is None or context.namespace is None else f"{context.namespace}\\{value}".strip("\\")
        return replace(context, namespace=joined)

    def register(self, chain: list[_Link], terminal: _Link, context: _Context, nameless: tuple[tuple[str, int, int], ...] = ()) -> None:
        name, args, number = terminal
        if context.broken:
            raise _Unreadable(context.broken)
        if name in _VERBS or name == "match":
            offset = 1 if name == "match" else 0
            if len(args) <= offset:
                raise _Unreadable("unsupported_registration")
            verbs = [v.upper() for v in _strings(args[0])] if name == "match" else [_VERBS[name]]
            path = f"{context.prefix}/{_literal(args[offset])}"
            handler = _handler(args[offset + 1], context) if len(args) > offset + 1 else "?"
            written = _handler_class(args[offset + 1], context) if len(args) > offset + 1 else ""
            named_by = _class_node(args[offset + 1], context) if len(args) > offset + 1 else None
            for segments in _variants(path):
                for verb in verbs:
                    self.add((number, lines(args[-1])[1]), verb, segments, handler, written, named_by, nameless)
        elif name in ("resource", "apiResource"):
            self.resource(chain, name, args, number, context)
        else:
            raise _Unreadable("unsupported_registration")

    def resource(self, chain: list[_Link], kind: str, args: list[Node], number: int,
                 context: _Context) -> None:
        if len(args) < 2 or any(n == "shallow" for n, _, _ in chain):
            raise _Unreadable("unsupported_registration")
        controller = _class_name(args[1]) or (_string(args[1]) or "").rsplit("\\", 1)[-1]
        if not controller:
            raise _Unreadable("unsupported_registration")
        actions = [a for a, _, _ in _RESOURCE if kind == "resource" or a not in ("create", "edit")]
        limits = [(n, a[0]) for n, a, _ in chain if n in ("only", "except") and a]
        if len(args) > 2:
            for item in _array(args[2]) or []:
                option = _string(item[0])
                if option in ("only", "except") and len(item) == 2:
                    limits.append((option, item[1]))
                elif option not in ("names", "parameters", "middleware"):
                    raise _Unreadable("unsupported_registration")
        for how, value in limits:
            listed = _strings(value)
            actions = [a for a in actions if (a in listed) == (how == "only")]
        *parents, last = _literal(args[0]).split(".")
        base = "/".join([context.prefix, *(f"{p}/{PARAM}" for p in parents), last])
        for action, verb, tail in _RESOURCE:
            if action in actions:
                path = tuple(PARAM if s.startswith("{") else s for s in split_path(f"{base}/{tail}"))
                self.add((number, lines(args[-1])[1]), verb, path, f"{controller}.{action}",
                         _class_written(args[1]) or _in_namespace(_string(args[1]) or "", context),
                         _class_node(args[1], context) if _string(args[1]) is None else None)

    def add(self, at: Lines, verb: str, path: tuple[str, ...], handler: str, written: str,
            named_by: Node | None = None, nameless: tuple[tuple[str, int, int], ...] = ()) -> None:
        path = self.root + path
        method = handler.rpartition(".")[2]
        asked = self.controllers.asked(self.file, named_by, method) if named_by is not None else None
        file, where = asked or self.controllers.locate(self.file, written, method)
        route = Route(self.repo, self.file, at[0], verb, path, handler, ordered=True, lines=at,
                      handler_file=file, handler_lines=where, nameless=nameless)
        if self.result is not None and route not in self.result.routes:
            self.result.routes.append(route)


class LaravelRouteReader:
    name = "laravel-routes"
    version = f"3+{grammar_version('tree-sitter-php')}"
    side = "route"
    servers: tuple[str, ...] = ("php",)

    def __init__(self, servers: Servers | None = None) -> None:
        self._servers = servers

    def language(self, rel_path: str) -> str | None:
        if self._servers is not None and rel_path.endswith(".php") and not rel_path.endswith(".blade.php"):
            return "php"  # the server finds a controller wherever it is written
        return "php" if _is_route_file(rel_path) or _is_bootstrap(rel_path) or _is_controller(rel_path) else None

    def count_sites(self, files: dict[str, str]) -> int:
        return sum(_is_site(node) for name, source in files.items() if _is_route_file(name)
                   for node in walk(parse_loosely("php", source.encode("utf-8"))))

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        return with_server(self._servers, repo, "php", files, lambda server: self._read(repo, files, config, server))

    def _read(
        self, repo: str, files: dict[str, str], config: MapConfig, server: LanguageServer | None
    ) -> ReadResult:
        result = ReadResult()
        source = config.source(repo)
        root = split_path(source.prefix or "")
        trees: dict[str, Node] = {}
        for name, content in one_by_one(sorted(files.items())):
            try:
                trees[name] = parse("php", content)
            except ParseFailed as error:
                result.unread.append(Unread(repo, name, f"parse_error: {error}"))

        controllers = _Controllers(trees, server)
        mounted: dict[str, list[_Context]] = {}
        pending: list[tuple[str, _Context]] = []

        def mount(found: list[tuple[str, _Context]]) -> None:
            for target, context in found:
                if context not in mounted.setdefault(target, []):
                    mounted[target].append(context)
                    pending.append((target, context))

        for name, tree in trees.items():
            if _is_bootstrap(name) and any(n.type == "name" and text(n) in ("Route", "withRouting") for n in walk(tree)):
                found: list[tuple[str, _Context]] = []
                _Walker(repo, name, result, found, True, controllers=controllers).walk(tree, _Context())
                mount(found)
        for name in trees:
            if not _is_route_file(name):
                continue
            declared = source.file_prefixes.get(name.removeprefix(_module_of(name)))
            if declared is not None:
                mounted[name] = [_Context(declared)]
                pending = [p for p in pending if p[0] != name] + [(name, mounted[name][0])]
            elif name not in mounted and name.endswith("routes/web.php"):
                mount([(name, _Context())])  # the one file the framework serves without a prefix

        walked: set[str] = set()

        def read_file(name: str, context: _Context) -> None:
            walked.add(name)
            found: list[tuple[str, _Context]] = []
            _Walker(repo, name, result, found, False, root, controllers).walk(trees[name], replace(context, prefix_line=0))
            mount([(t, c) for t, c in found if t != name])

        while pending:
            name, context = pending.pop(0)
            if name in trees and _is_route_file(name):
                read_file(name, context)
        for name in trees:
            if _is_route_file(name) and name not in walked:
                read_file(name, _Context(broken="unmapped_route_prefix"))
        result.nameless = numbered(result.nameless)
        return result
