"""Where the names of a React Native app come from, for the readers of its screens and of what opens them."""

from __future__ import annotations

from collections.abc import Iterator

from kagkit.adapters.route_map.syntax import Node, named, required, text, walk
from kagkit.adapters.route_map.syntax import field as child
from kagkit.adapters.route_map.ts_calls import _FUNCTIONS, _SCOPES, Project, Ref, _label, _unwrap
from kagkit.adapters.route_map.ts_values import Unreadable, settle
from kagkit.domain.code_map import is_test_file


def of_navigation(package: str) -> bool:
    return package.startswith(("@react-navigation/", "react-navigation"))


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
