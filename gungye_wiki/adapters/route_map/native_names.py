"""Where the names of a React Native app come from, for the readers of its screens and of what opens them."""

from __future__ import annotations

from collections.abc import Iterator

from gungye_wiki.adapters.route_map.react import names_around, within
from gungye_wiki.adapters.route_map.syntax import Node, lines, named, required, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_calls import (
    _CLASSES, _FUNCTIONS, _SCOPES, Project, Ref, Symbol, _function, _label, _site_line, _string, _unwrap, enclosing_function,
)
from gungye_wiki.adapters.route_map.ts_screens import _ELEMENTS, _opening, _tag
from gungye_wiki.adapters.route_map.ts_values import Unreadable, settle
from gungye_wiki.domain.code_map import is_test_file
from gungye_wiki.domain.route_map import SCREEN, Call, Gap, Lines, Path
from gungye_wiki.ports.route_map import ReadResult

_DEPTH = 12
Shown = tuple[str, str, Lines]  # name, file and lines of the function that draws a screen
_NESTED: Shown = ("closure", "", (0, 0))  # a navigator inside another one, or a function without a name


def of_navigation(package: str) -> bool:
    return package.startswith(("@react-navigation/", "react-navigation"))


def packages(root: Node) -> set[str]:
    """What the import statements of a file name."""
    return {_string(where) for node in walk(root) if node.type == "import_statement" and (where := child(node, "source")) is not None}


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


def opens(repo: str, result: ReadResult, at: Ref, screen: Path | str, detail: str = "") -> None:
    """Note that the statement at `at` opens a screen; a text instead of a path is why it is not known which."""
    function, where = enclosing_function(at)
    line, end = _site_line(at), lines(at.node)[1]
    if isinstance(screen, str):
        result.gaps.append(Gap("call", screen, repo, at.file, line, SCREEN, "", detail, line_end=end, function=function, function_lines=where))
    else:
        result.calls.append(Call(repo, at.file, line, SCREEN, screen, function=function, line_end=end, function_lines=where))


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
        return self.of(symbol, depth)

    def given(self, at: Ref) -> Shown | None:
        """The same for what a file exports: a function there is the screen itself."""
        return self._named(at) if at.node.type in _FUNCTIONS else self.shown(at)

    def of(self, symbol: Symbol | None, depth: int = 0) -> Shown | None:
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
    return node.type == "call_expression" and maker(project, at.at(node)) != ""


def maker(project: Project, call: Ref) -> str:
    """The package whose `create...Navigator` is called, else ""."""
    function = _function(call.node)
    package, name = taken_from(project, call.at(function)) if function is not None else ("", "")
    return package if of_navigation(package) and name.startswith("create") and name.endswith("Navigator") else ""
