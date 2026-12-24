"""The names that a row had before: what is written elsewhere under an old name still finds it.

An ordinary table, `former_name (name, node)`: `node` is what the row is called now. Every write settles it, no command does."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass

from kagkit.domain.model import Rows
from kagkit.domain.qualified_name import meant
from kagkit.domain.redaction import column_values
from kagkit.domain.row_hash import format_row_key, parse_row_key

TABLE = "former_name"
_NODES_IN_KEY = {"node": (0,), "edge": (0, 2), "node_concept": (0,), "chunk_node": (1,)}


def settled(rows: Rows, moved: Mapping[str, Collection[str]]) -> Rows:
    """`moved`: the key of a row -> the keys it had before this write. The names of a row that is gone go with it, and a name
    that holds a sensitive value is not kept."""
    now: dict[str, str] = {}
    for key, olds in moved.items():
        table, parts = parse_row_key(key)
        if table == "node":
            now |= {parse_row_key(old)[1][0]: parts[0] for old in olds}
    there = {str(n["id"]) for n in rows.table("node")}
    now = {old: new for old, new in now.items() if new in there}  # a rename that was refused changes nothing here
    names = {(str(r["name"]), now.get(str(r["node"]), str(r["node"]))) for r in rows.table(TABLE)} | {*now.items()}
    result = rows.copy()
    result.set_table(TABLE, [
        {"name": name, "node": node} for name, node in sorted(names)
        if node in there and name != node and not column_values({"name": name}, "name")])
    return result


@dataclass(frozen=True)
class Found:
    """`ids`: what the given name means. More than one: a person has to choose. `former`: it is an old name of the one in `ids`;
    `also` then has the others that are called so today."""

    ids: tuple[str, ...]
    former: bool = False
    also: tuple[str, ...] = ()


def find(rows: Rows, given: str) -> Found:
    ids = [str(n["id"]) for n in rows.table("node")]
    today = meant(given, ids)
    if today == [given]:
        return Found((given,))
    before = tuple(sorted({str(r["node"]) for r in rows.table(TABLE) if r["name"] == given}))
    if not before:
        return Found(tuple(today))
    return Found(before, True, tuple(i for i in today if i not in before))


def find_in_key(rows: Rows, row_key: str) -> Found:
    """`find` for a row key: `ids` are row keys, `also` those that hold a name of today where `ids` hold what was renamed."""
    table, parts = parse_row_key(row_key)
    keys, former = [(parts, False)], False
    for at in _NODES_IN_KEY.get(table, ()):
        one = find(rows, parts[at])
        former |= one.former
        meant_here = [*((i, False) for i in one.ids or (parts[at],)), *((i, True) for i in one.also)]
        keys = [((*k[:at], i, *k[at + 1:]), other or also) for k, other in keys for i, also in meant_here]
    made = [(format_row_key(table, k), other) for k, other in keys]
    if len(made) > 1:
        known = {format_row_key(table, k) for k in rows.by_key(table)}
        made = [(k, other) for k, other in made if k in known]
    ids = tuple(k for k, other in made if not other)
    also = tuple(k for k, other in made if other)
    return Found(ids, former, also) if ids else Found(also)


def find_key(rows: Rows, row_key: str) -> list[str]:
    """The row keys that a key with old names in it can mean; the same key when nothing in it is an old name."""
    return list(find_in_key(rows, row_key).ids)
