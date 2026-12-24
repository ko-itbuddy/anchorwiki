"""Which stored rows refer to which, and the number that each row is stored under."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from kagkit.domain import tsid
from kagkit.domain.model import TABLE_ORDER, Rows, row_pk_tuple
from kagkit.domain.row_hash import KEY_SEP, key_as_said, parse_row_key
from kagkit.domain.row_time import TIMED_TABLES
from kagkit.domain.row_uids import Key, Uids, first_key, key_of

# Column that names another row -> (what it names, how the column with its number is called).
REFERENCES: dict[str, dict[str, tuple[str, str]]] = {
    "edge": {"src": ("node", "src"), "dst": ("node", "dst")},
    "evidence": {"row_key": ("item", "item"), "source": ("source", "source")},
    "chunk": {"source": ("source", "source"), "parent_id": ("chunk", "parent")},
    "chunk_node": {"chunk_id": ("chunk", "chunk"), "node_id": ("node", "node")},
    "concept_rel": {"src": ("concept", "src"), "dst": ("concept", "dst")},
    "term": {"concept": ("concept", "concept")},
    "node_concept": {"node_id": ("node", "node"), "concept": ("concept", "concept")},
    "review": {"row_key": ("item", "item")},
    "former_name": {"node": ("node", "node")},
}
NAMED = {"source": "name", "node": "id", "chunk": "chunk_id", "concept": "key"}  # what others refer to by this column

def with_parents(rows: Rows, keys: Iterable[tuple[str, tuple[Any, ...]]]) -> Rows:
    """The rows with these keys (table, primary key), their evidence and reviews, and every row that one of them refers to, up to
    those that refer to nothing. A row that is not there is simply missing."""
    todo = list(keys)
    named = {f"{table}:{KEY_SEP.join(map(str, pk))}" for table, pk in todo}
    todo += [(table, row_pk_tuple(table, row)) for table in ("evidence", "review") for row in rows.table(table) if row["row_key"] in named]
    there: dict[str, dict[tuple[Any, ...], dict[str, Any]]] = {}
    found: dict[str, dict[tuple[Any, ...], dict[str, Any]]] = {}
    while todo:
        table, pk = todo.pop()
        if table not in there:
            there[table], found[table] = rows.by_key(table), {}
        row = there[table].get(pk)
        if row is None or pk in found[table]:
            continue
        found[table][pk] = row
        for column, (kind, _) in REFERENCES.get(table, {}).items():
            if kind != "item":
                todo.append((kind, (row[column],)))
            elif row[column].partition(":")[0] in TIMED_TABLES:
                try:
                    todo.append(parse_row_key(row[column]))
                except ValueError:  # no key of any row
                    pass
    made = Rows()
    for table, items in found.items():
        made.set_table(table, list(items.values()))
    return made


def numbers_for(rows: Rows, uids: Uids) -> dict[Key, int]:
    """The number of every row: the one it is stored with, else the first free one that its key makes. A view holds rows that are
    stored nowhere, such as passages cut again and rows of a test."""
    found: dict[Key, int] = {}
    taken = set(uids.values())
    for table in TABLE_ORDER:
        for row in rows.table(table):
            key, turn = key_of(table, row), 0
            if (uid := uids.get(key)) is None:
                while (free := tsid.from_key(table, first_key(table, row), turn)) in taken:
                    turn += 1
                taken.add(uid := free)
            found[key] = uid
    return found


def numbers_by_name(rows: Rows, numbers: Mapping[Key, int]) -> dict[str, dict[Any, int]]:
    """Kind of row -> the name it is referred to by -> its number. Of all rows at once: evidence stands before the rows that
    it supports, so no table may be filled with what only the tables before it have told."""
    found: dict[str, dict[Any, int]] = {kind: {} for kind in (*NAMED, "item")}
    for table in TABLE_ORDER:
        if table not in NAMED and table not in TIMED_TABLES:
            continue
        for row in rows.table(table):
            uid = numbers[key_of(table, row)]
            if table in NAMED:
                found[table][row[NAMED[table]]] = uid
            if table in TIMED_TABLES:
                found["item"][key_as_said(table, row)] = uid
    return found
