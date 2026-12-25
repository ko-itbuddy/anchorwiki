"""Screens of a React Native app, as React Navigation is told them: in markup or in an object.

A screen is a route with the verb `SCREEN` and its name as the path; its handler is the component that
draws it. A name that is not written out is a gap, never a screen with a guessed name.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

from kagkit.adapters.route_map.backend import with_server
from kagkit.adapters.route_map.react import names_around, within
from kagkit.adapters.route_map.syntax import Node, ParseFailed, grammar_version, line, lines, named, parse, parse_loosely, required, text, walk
from kagkit.adapters.route_map.syntax import field as child
from kagkit.adapters.route_map.ts_calls import (
    _CLASSES, _FUNCTIONS, _SCOPES, Project, Ref, TsCallReader, _arguments, _function, _label, _string, _unwrap, enclosing_function,
    grammar_of,
)
from kagkit.adapters.route_map.ts_screens import _ELEMENTS, _attributes, _given, _opening, _tag
from kagkit.adapters.route_map.ts_values import Unreadable, settle
from kagkit.domain.code_map import is_test_file
from kagkit.domain.now_reading import one_by_one
from kagkit.domain.route_map import SCREEN, Gap, Lines, MapConfig, Route, Unread, split_path
from kagkit.ports.lsp import LanguageServer, Servers
from kagkit.ports.route_map import ReadResult

_WORDS = ("react-navigation",)  # cheap: without one of them a file takes nothing from these libraries
_DEPTH = 12
Shown = tuple[str, str, Lines]  # name, file and lines of the function that draws a screen
_NESTED: Shown = ("closure", "", (0, 0))  # a navigator inside another one: no function to look for


def _of_navigation(package: str) -> bool:
    return package.startswith(("@react-navigation/", "react-navigation"))


def _takes(name: str, source: str) -> bool:
    if name.endswith(".json") or is_test_file(name) or not any(word in source for word in _WORDS):
        return False
    return any(
        _of_navigation(_string(where)) for node in walk(parse_loosely(grammar_of(name), source.encode("utf-8")))
        if node.type == "import_statement" and (where := child(node, "source")) is not None)


def _is_site(node: Node) -> bool:
    """`<Stack.Screen name=.. component=..>`: what a screen looks like, to notice a reader that reads too few."""
    return node.type in _ELEMENTS and _tag(node).endswith(".Screen") and _attributes(node)[0].keys() >= {"name", "component"}


class NativeScreenReader:
    name = "native-screens"
    version = f"1+{grammar_version('tree-sitter-typescript')}"
    side = "route"
    servers: tuple[str, ...] = ("typescript",)

    def __init__(self, servers: Servers | None = None) -> None:
        self._servers = servers
        self._wanted = TsCallReader(servers)

    def language(self, rel_path: str) -> str | None:
        return None if rel_path.endswith(".vue") else self._wanted.language(rel_path)

    def count_sites(self, files: dict[str, str]) -> int:
        if not any(_takes(*item) for item in files.items()):
            return 0
        return sum(
            _is_site(node) for name, source in files.items() if ".Screen" in source and not is_test_file(name)
            for node in walk(parse_loosely(grammar_of(name), source.encode("utf-8"))))

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        if not any(_takes(*item) for item in files.items()):
            return ReadResult()
        return with_server(self._servers, repo, "typescript", files, lambda server: self._read(repo, files, server))

    @staticmethod
    def _read(repo: str, files: dict[str, str], server: LanguageServer | None) -> ReadResult:
        result, project = ReadResult(), Project(server)
        for name, source in one_by_one(sorted(files.items())):
            if name.endswith(".json"):
                continue
            try:
                project.load(name, parse(grammar_of(name), source))
            except ParseFailed as error:
                result.unread.append(Unread(repo, name, f"parse_error: {error}"))
        _Navigators(repo, project, result).run()
        return result


def nodes_of(project: Project) -> Iterator[Ref]:
    """Every node of the files that are no tests."""
    for name, module in project.modules.items():
        if not is_test_file(name):
            yield from (module.root.at(node) for node in walk(module.root.node))


def name_of(node: Node) -> str:
    """What a gap says of a place that is not written out: its name, never a line of the source."""
    node = _unwrap(node)
    return text(node) if node.type in ("identifier", "member_expression") else ""


def written(project: Project, at: Ref) -> str | None:
    """The text an expression stands for, also through constants; None when it is only known while the program runs."""
    try:
        parts = settle(project.value(at))
    except Unreadable:
        return None
    return "".join(p[1] for p in parts) if parts and all(p[0] == "lit" for p in parts) else None


def taken_from(project: Project, at: Ref) -> tuple[str, str]:
    """(package, name there) of what `create` or `Nav.create` is imported as; ("", "") when it is of this repository."""
    node, member = _unwrap(at.node), ""
    if node.type == "member_expression":
        node, member = required(node, "object"), text(child(node, "property"))
    if node.type != "identifier":
        return "", ""
    found = project.lookup(text(node), at.at(node))
    found = project.follow(found, at, 0) if found is not None else None
    if found is None or found.kind != "import":
        found = project.resolve(text(node), at.at(node))
    if found is None or found.kind != "import":
        return "", ""
    return found.source, member or found.name


def destructured(project: Project, at: Ref) -> tuple[str, Ref | None] | None:
    """(`Screen`, `create()`) for the name `Screen` of `const { Screen } = create()`; the second is None for a parameter."""
    name, node = text(at.node), at.node.parent
    while node is not None:
        if node.type in _FUNCTIONS:
            for parameter in project.parameters(at.at(node)):
                pattern = child(parameter, "pattern") or parameter
                if (key := _key_in(pattern, name)) is not None:
                    return key, None
                if text(pattern) == name:
                    return None
        elif node.type in _SCOPES and name in project.table(at.at(node)):
            for statement in named(node):
                for item in named(child(statement, "declaration") or statement):
                    if item.type == "variable_declarator" and (key := _key_in(required(item, "name"), name)) is not None:
                        value = child(item, "value")
                        return (key, at.at(value)) if value is not None else None
            return None
        node = node.parent
    return None


def _key_in(pattern: Node, name: str) -> str | None:
    """`navigation` for the name `nav` in `{ navigation: nav }`"""
    for part in named(pattern) if pattern.type == "object_pattern" else ():
        if part.type == "object_assignment_pattern":
            part = required(part, "left")
        if part.type == "shorthand_property_identifier_pattern" and text(part) == name:
            return name
        if part.type == "pair_pattern" and text(child(part, "value")) == name:
            return _label(required(part, "key"))
    return None


class Components:
    """The function that draws what an expression names."""

    def __init__(self, project: Project) -> None:
        self.project = project

    def shown(self, at: Ref, depth: int = 0) -> Shown | None:
        node = _unwrap(at.node)
        if depth > _DEPTH:
            return None
        if makes_navigator(self.project, at.at(node)):
            return _NESTED
        if node.type in _FUNCTIONS:
            return self._drawn(at.at(node), depth)
        if node.type in _CLASSES:
            return self._class(at.at(node))
        if (inside := within(node, names_around(node))) is not None:
            return self._named(at.at(inside)) if inside.type in _FUNCTIONS else self.shown(at.at(inside), depth + 1)
        if node.type == "member_expression":
            found = self.project.function_of(at.at(node))
            return self._named(found) if found is not None else None
        symbol = self.project.resolve(text(node), at.at(node)) if node.type in ("identifier", "shorthand_property_identifier") else None
        if symbol is None or symbol.ref is None:
            return None
        if symbol.kind == "func":
            return self._named(symbol.ref)
        if symbol.kind == "class":
            return self._class(symbol.ref)
        return self.shown(symbol.ref, depth + 1) if symbol.kind == "var" else None

    @staticmethod
    def _named(function: Ref) -> Shown:
        name, where = enclosing_function(function.at(child(function.node, "body") or function.node))
        return (name, function.file, where) if name else _NESTED

    def _class(self, cls: Ref) -> Shown | None:
        method = self.project.member_of_class(cls, "render")
        return self._named(method[1]) if method is not None and method[0] == "method" else None

    def _drawn(self, function: Ref, depth: int) -> Shown | None:
        """`(props) => <Orders {...props} />`: the one component that a function without a name shows."""
        body = _unwrap(required(function.node, "body"))
        if body.type == "statement_block":
            given = [n for n in named(body) if n.type == "return_statement"]
            if len(named(body)) != 1 or len(given) != 1 or not named(given[0]):
                return None
            body = _unwrap(named(given[0])[0])
        inside = [n for n in walk(body) if n.type in _ELEMENTS and not _tag(n)[:1].islower()]
        name = child(_opening(body), "name") if body.type in _ELEMENTS else None
        if name is None or len(inside) != 1 or inside[0] != body:
            return None
        return self.shown(function.at(name), depth + 1)


def makes_navigator(project: Project, at: Ref, depth: int = 0) -> bool:
    """Whether an expression stands for what `createStackNavigator()` of React Navigation gives."""
    node = _unwrap(at.node)
    if depth > _DEPTH:
        return False
    if node.type == "identifier":
        found = project.resolve(text(node), at.at(node))
        return found is not None and found.kind == "var" and found.ref is not None and makes_navigator(project, found.ref, depth + 1)
    return node.type == "call_expression" and _maker(project, at.at(node)) != ""


def _maker(project: Project, call: Ref) -> str:
    """The package whose `create...Navigator` is called, else ""."""
    function = _function(call.node)
    package, name = taken_from(project, call.at(function)) if function is not None else ("", "")
    return package if _of_navigation(package) and name.startswith("create") and name.endswith("Navigator") else ""


class _Navigators:
    def __init__(self, repo: str, project: Project, result: ReadResult) -> None:
        self.repo, self.project, self.result = repo, project, result
        self.components = Components(project)

    def run(self) -> None:
        for at in nodes_of(self.project):
            if at.node.type in _ELEMENTS:
                self._element(at)
            elif at.node.type == "call_expression" and (package := _maker(self.project, at)):
                self._object(at, package)

    # ---- markup ------------------------------------------------------------

    def _element(self, at: Ref) -> None:
        tag = child(_opening(at.node), "name")
        if tag is None or not text(tag).endswith("Screen"):
            return
        attributes, unknown = _attributes(at.node)
        if not self._is_screen(at.at(tag)):
            holder = child(tag, "object") if _is_site(at.node) else None
            if holder is not None and not taken_from(self.project, at.at(holder))[0].startswith("expo-router"):
                self._gap(at, "unknown_navigator", text(holder))
            return
        name = _given(attributes.get("name"))
        if name is None or unknown:
            self._gap(at, "dynamic_screen", name_of(name) if name is not None else "")
            return
        shown = _given(attributes.get("component"))
        if shown is None and at.node.type == "jsx_element":
            inside = [_given(n) for n in named(at.node) if n.type == "jsx_expression"]
            shown = inside[0] if len(inside) == 1 else None
        self._screen(at, at.at(name), at.at(shown) if shown is not None else None)

    def _is_screen(self, tag: Ref) -> bool:
        """`Stack.Screen`, or `Screen` of `const { Screen } = createStackNavigator()`."""
        if tag.node.type == "member_expression":
            return text(child(tag.node, "property")) == "Screen" and makes_navigator(self.project, tag.at(required(tag.node, "object")))
        found = destructured(self.project, tag) if tag.node.type == "identifier" else None
        return found is not None and found[0] == "Screen" and found[1] is not None and makes_navigator(self.project, found[1])

    # ---- objects -----------------------------------------------------------

    def _object(self, call: Ref, package: str) -> None:
        given = _arguments(call.node)
        if not given:
            return  # its screens are in the markup
        literal = self.project.object_literal(call.at(given[0]))
        if literal is None:
            self._gap(call, "dynamic_screen", name_of(given[0]))
        elif package.startswith("@react-navigation/"):
            self._group(literal)
        else:
            self._screens(literal)

    def _group(self, literal: Ref) -> None:
        """`{ screens: {..}, groups: { member: { screens: {..} } } }`"""
        entries = self.project.entries(literal)[0]
        if (screens := entries.get("screens")) is not None:
            self._within(screens, self._screens)
        if (groups := entries.get("groups")) is not None:
            self._within(groups, self._groups)

    def _groups(self, literal: Ref) -> None:
        for group in self.project.entries(literal)[0].values():
            self._within(group, self._group)

    def _within(self, at: Ref, read: Callable[[Ref], None]) -> None:
        if (literal := self.project.object_literal(at)) is not None:
            read(literal)
        else:
            self._gap(at, "dynamic_screen", name_of(at.node))

    def _screens(self, literal: Ref, depth: int = 0) -> None:
        for entry in named(literal.node):
            at = literal.at(entry)
            if entry.type == "spread_element":
                inside = self.project.object_literal(at.at(named(entry)[0])) if depth < _DEPTH else None
                if inside is not None:
                    self._screens(inside, depth + 1)
                else:
                    self._gap(at, "dynamic_screen", name_of(named(entry)[0]))
                continue
            key = child(entry, "key") or entry
            if key.type == "computed_property_name":
                self._screen(at, at.at(named(key)[0]), self._component(at.at(required(entry, "value"))))
            elif (known := self.project.property_of(literal, entry)) is not None:
                self._add(at, known[0], self._component(known[1]))

    def _component(self, given: Ref) -> Ref:
        """`Order` of `Order`, of `{ screen: Order }` and of `createNativeStackScreen({ screen: Order })`."""
        node = _unwrap(given.node)
        if node.type == "call_expression" and len(inside := _arguments(node)) == 1 and inside[0].type == "object":
            if _of_navigation(taken_from(self.project, given.at(_function(node) or node))[0]) and not _maker(self.project, given.at(node)):
                node = inside[0]
        if node.type != "object":
            return given
        return self.project.entries(given.at(node))[0].get("screen", given)

    # ---- what was found ----------------------------------------------------

    def _screen(self, at: Ref, name: Ref, shown: Ref | None) -> None:
        said = written(self.project, name)
        if said:
            self._add(at, said, shown)
        else:
            self._gap(at, "dynamic_screen", name_of(name.node))

    def _add(self, at: Ref, name: str, shown: Ref | None) -> None:
        found = self.components.shown(shown) if shown is not None else None
        if found is None:
            open_name = _function(shown.node) if shown is not None and shown.node.type == "call_expression" else shown.node if shown else None
            found = name_of(open_name) if open_name is not None else "", "", (0, 0)
        route = Route(self.repo, at.file, line(at.node), SCREEN, split_path(name), found[0], lines=lines(at.node),
                      handler_file=found[1], handler_lines=found[2])
        # The same component under the same name in two navigators is one screen.
        if not any(r.path == route.path and r.handler_file and (r.handler, r.handler_file, r.handler_lines) == found
                   for r in self.result.routes):
            self.result.routes.append(route)

    def _gap(self, at: Ref, reason: str, detail: str) -> None:
        self.result.gaps.append(Gap("route", reason, self.repo, at.file, line(at.node), SCREEN, "", detail, line_end=lines(at.node)[1]))
