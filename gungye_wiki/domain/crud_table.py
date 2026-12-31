"""Who creates, reads, updates and deletes the rows of one table: one line for each function.

A cell is empty only where the code was read and nothing was found. Where the code does not say what it does, a relation was
left out, a place in the function is still open, or the program has not read the function, the cell is not known.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.domain.table_access import CREATE, DELETE, READ, UNKNOWN_VALUE, UPDATE, WRITE

COLUMNS = "CRUD"
_COLUMN = {CREATE: "C", READ: "R", UPDATE: "U", DELETE: "D"}
# The relation of an open place or of a relation of no kind -> the cells that it may belong into.
NOT_KNOWN = {CREATE: "C", READ: "R", UPDATE: "U", DELETE: "D", WRITE: "CUD", "reads_or_writes": "CRUD"}
_SAVES = ("save", "merge", "add")  # words of the code that create or change a row and never delete one


@dataclass
class Row:
    id: str
    found: dict[str, list[tuple[Mapping[str, Any], Mapping[str, Any]]]] = field(default_factory=lambda: {c: [] for c in COLUMNS})
    unsaid: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = field(default_factory=list)  # `writes`: (group, item) of no kind
    unknown: set[str] = field(default_factory=set)


def in_table(group: Mapping[str, Any]) -> bool:
    """Whether a list of relations of a table is shown as cells of it: what code does to its rows."""
    return group["direction"] == "in" and (group["rel"] in _COLUMN or group["rel"] == WRITE)


def may_be(item: Mapping[str, Any]) -> str:
    """The cells that a relation of no kind may belong into."""
    return "CU" if str(item.get("said", "")).startswith(_SAVES) else NOT_KNOWN[WRITE]


def crud_rows(groups: Sequence[Mapping[str, Any]], open_in: Mapping[str, str]) -> list[Row]:
    """`groups`: the lists of one table. `open_in`: function -> the cells that an open place in it may belong into.

    A function has a line when it has a relation that holds. The cells of a relation that is left out, because its evidence has
    changed or could not be checked, are not known.
    """
    rows: dict[str, Row] = {}
    for group in filter(in_table, groups):
        for item in group["items"]:
            row = rows.setdefault(item["id"], Row(item["id"]))
            if group["rel"] == WRITE:
                row.unsaid.append((group, item))
                row.unknown.update(may_be(item))
                continue
            row.found[_COLUMN[group["rel"]]].append((group, item))
            if group.get("apart") == UNKNOWN_VALUE:  # it marks a row as deleted, or takes the mark away
                row.unknown.add("D")
    for row in rows.values():  # that nothing else was found means something only where the program has read the function
        if all(item.get("by_hand") for _, item in (*row.unsaid, *(e for found in row.found.values() for e in found))):
            row.unknown.update(COLUMNS)
    for group in filter(in_table, groups):
        for other in group.get("unsaid", ()):
            if other in rows:
                rows[other].unknown.update(NOT_KNOWN[group["rel"]])
    for one, cells in open_in.items():
        if one in rows:
            rows[one].unknown.update(cells)
    return [rows[one] for one in sorted(rows)]


__all__ = ["COLUMNS", "NOT_KNOWN", "Row", "crud_rows", "in_table", "may_be"]
