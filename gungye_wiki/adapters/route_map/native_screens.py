"""Screens of a React Native app: here those that React Navigation is told, in markup or in an object.

A screen is a route with the verb `SCREEN` and its name as the path; its handler is the component that
draws it. A name that is not written out is a gap, never a screen with a guessed name.
"""

from __future__ import annotations

from collections.abc import Callable

from gungye_wiki.adapters.route_map.backend import with_server
from gungye_wiki.adapters.route_map.expo_routes import EXPO, ExpoFiles, ExpoMoves
from gungye_wiki.adapters.route_map.native_modules import EXPO_MODULES, REACT_NATIVE, ModuleCalls
from gungye_wiki.adapters.route_map.native_modules import WORDS as MODULE_WORDS
from gungye_wiki.adapters.route_map.native_moves import Moves
from gungye_wiki.adapters.route_map.native_names import (
    Components, destructured, maker, makes_navigator, name_of, nodes_of, of_navigation, packages, taken_from, written,
)
from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, grammar_version, line, lines, named, parse, parse_loosely, required, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_calls import (
    Project, Ref, TsCallReader, _arguments, _function, _unwrap, grammar_of,
)
from gungye_wiki.adapters.route_map.ts_screens import _ELEMENTS, _attributes, _given, _opening, _tag
from gungye_wiki.domain.code_map import is_test_file
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.route_map import SCREEN, Gap, MapConfig, Route, Unread, split_path
from gungye_wiki.ports.lsp import LanguageServer, Servers
from gungye_wiki.ports.route_map import ReadResult

# The libraries it reads, as adapters/libraries/known.toml names them: a screen is a route of the app.
READS = {"npm": ("@react-navigation", EXPO)}
_WORDS = ("react-navigation", EXPO)  # cheap: without one of them a file takes nothing from these libraries
_NATIVE = (REACT_NATIVE, *EXPO_MODULES)
_DEPTH = 12


def _takes(name: str, source: str) -> bool:
    calls_out = any(word in source for word in MODULE_WORDS)
    if name.endswith(".json") or is_test_file(name) or not (calls_out or any(word in source for word in _WORDS)):
        return False
    taken = packages(parse_loosely(grammar_of(name), source.encode("utf-8")))
    return any(of_navigation(p) or p == EXPO or calls_out and p in _NATIVE for p in taken)


def _is_site(node: Node) -> bool:
    """`<Stack.Screen name=.. component=..>`: what a screen looks like, to notice a reader that reads too few."""
    return node.type in _ELEMENTS and _tag(node).endswith(".Screen") and _attributes(node)[0].keys() >= {"name", "component"}


class NativeScreenReader:
    """The screens, what opens them, and the calls that leave JavaScript."""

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
        for reading in (_Navigators, ExpoFiles, Moves, ExpoMoves, ModuleCalls):
            reading(repo, project, result).run()
        return result


class _Navigators:
    def __init__(self, repo: str, project: Project, result: ReadResult) -> None:
        self.repo, self.project, self.result = repo, project, result
        self.components = Components(project)

    def run(self) -> None:
        for at in nodes_of(self.project):
            if at.node.type in _ELEMENTS:
                self._element(at)
            elif at.node.type == "call_expression" and (package := maker(self.project, at)):
                self._object(at, package)

    # ---- markup ------------------------------------------------------------

    def _element(self, at: Ref) -> None:
        tag = child(_opening(at.node), "name")
        if tag is None or not text(tag).endswith("Screen"):
            return
        attributes, unknown = _attributes(at.node)
        if not self._is_screen(at.at(tag)):
            holder = child(tag, "object") if _is_site(at.node) else None
            if holder is not None and not taken_from(self.project, at.at(holder))[0].startswith(EXPO):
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
            if of_navigation(taken_from(self.project, given.at(_function(node) or node))[0]) and not maker(self.project, given.at(node)):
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
