"""Port of an algorithm that puts nodes of a KB into groups."""

from __future__ import annotations

from typing import Protocol, Sequence

from gungye_wiki.domain.grouping import Group, GroupEdge, GroupNode


class Grouper(Protocol):
    name: str
    version: str  # changes when the same input would give different groups

    def group(self, nodes: Sequence[GroupNode], edges: Sequence[GroupEdge]) -> list[Group]:
        """(key, label, member ids) of each group. The same input gives the same result in whatever
        order it comes, and the result keeps the rules of `gungye_wiki.domain.grouping.broken_rules`."""
        ...
