"""The functions that Java files declare, under the names that the map gives them.

Whoever finds something in Java code asks here with a place or with a class and a bare name; nobody puts a name together."""

from __future__ import annotations

from gungye_wiki.adapters.call_graph.java_parameters import java_types
from gungye_wiki.adapters.call_graph.sites import syntax_code
from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, field, point


class JavaDeclarations:
    def __init__(self) -> None:
        self._names: dict[int, dict[tuple[int, int], str]] = {}  # root of a file -> where a name stands -> the name in full
        self.unread: dict[int, str] = {}  # root of a file whose functions the map cannot name either -> why

    def name_at(self, root: Node, routine: Node) -> str:
        """`Outer.Inner.find(Long)` for the declaration `routine` in the file `root`; "" in a file of `unread`."""
        if root.id not in self._names:
            try:
                found = syntax_code(root, java_types, "java").definitions
            except ParseFailed as error:
                found, self.unread[root.id] = [], str(error)
            self._names[root.id] = {(d.row, d.column): d.symbol.qualname for d in found if d.symbol.kind == "function"}
        name = field(routine, "name")
        return "" if name is None else self._names[root.id].get(point(name), "")


def without_a_body(methods: list[Node]) -> list[Node]:
    """The methods that a framework has to make: one with a body of its own is run as it is written."""
    return [m for m in methods if field(m, "body") is None]
