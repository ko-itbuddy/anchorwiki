"""Rows that stand twice because a merge kept the lines of both sides."""

from __future__ import annotations

from typing import Any

from kagkit.domain.model import row_pk_tuple


def _from_a_pack(table: str, row: dict[str, Any]) -> bool:
    return table == "term" and str(row["evidence"]).startswith("pack:")


def each_once(table: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every row once. ValueError names a row that the two sides wrote differently.

    A word that two packs begin with is the same word: the pack that is first by name is kept as its origin.
    """
    found: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        key = row_pk_tuple(table, row)
        other = found.setdefault(key, row)
        if other == row:
            continue
        if not (_from_a_pack(table, other) and _from_a_pack(table, row)):
            name = "|".join(map(str, key))
            raise ValueError(f"{table}.sql: {name!r} stands there twice with different content, as after a merge that kept both sides. Keep one line")
        found[key] = min(other, row, key=lambda r: str(r["evidence"]))
    return list(found.values())
