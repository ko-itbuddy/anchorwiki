"""The default: no groups."""

from __future__ import annotations

from collections.abc import Sequence

from gungye_wiki.domain.grouping import Group, GroupEdge, GroupNode


class NoGrouper:
    name = "none"
    version = "1"

    def group(self, nodes: Sequence[GroupNode], edges: Sequence[GroupEdge]) -> list[Group]:
        return []
