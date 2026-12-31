"""One group for each table: the table and the code that reads or writes it. The example of docs/grouper.md."""

from __future__ import annotations

from collections.abc import Sequence

from gungye_wiki.domain.grouping import Group, GroupEdge, GroupNode
from gungye_wiki.domain.table_access import READ, WRITES


class ByTable:
    name = "by-table"
    version = "1"

    def group(self, nodes: Sequence[GroupNode], edges: Sequence[GroupEdge]) -> list[Group]:
        tables = {node.id: node.label for node in nodes if node.type == "table"}
        users: dict[str, set[str]] = {}
        for src, rel, dst in edges:
            if (rel == READ or rel in WRITES) and dst in tables:
                users.setdefault(dst, set()).add(src)
        # The id of the table is the key: it stays when code around the table changes.
        return [Group(table, tables[table], (table, *sorted(users[table]))) for table in sorted(users)]
