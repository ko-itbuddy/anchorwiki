"""Rows that stand twice in a dump. Dumps are sorted, so that happens only where a merge kept the lines of both sides."""

from __future__ import annotations

from typing import Any

from kagkit.domain.model import row_pk_tuple
from kagkit.domain.table_files import path_of

_NUMBERED = {"evidence": "seq", "review": "round"}


def _from_a_pack(table: str, row: dict[str, Any]) -> bool:
    return table == "term" and str(row["evidence"]).startswith("pack:")


def say_differently(file: str, what: str, before: int, at: int, *, count: str = "") -> str:
    """`file`: its name (`domain/table_files.py`). `before`, `at`: two lines, counted from 0."""
    both = f", or give one of them another number ({count}) to keep both" if count else ""
    return (
        f"{path_of(file)}: lines {before + 1} and {at + 1} are both {what} and say different things, "
        f"as after a merge that kept both sides. While the merge is not committed, uv run scripts/migrate.py --merge --kb <dir> shows both; "
        f"else take out the wrong one{both}")


def each_once(table: str, rows: list[dict[str, Any]], file: str = "") -> list[dict[str, Any]]:
    """Every row once; `rows` are the lines of the file in their order. `file`: its name, where it is a part of the table.

    A word that two packs begin with is the same word: the pack that is first by name is kept as its origin.
    ValueError names a row that the two sides wrote differently, and never what they wrote: it may be private.
    """
    first: dict[tuple[Any, ...], int] = {}
    for at, row in enumerate(rows):
        key = row_pk_tuple(table, row)
        before = first.setdefault(key, at)
        if rows[before] == row:
            continue
        if _from_a_pack(table, rows[before]) and _from_a_pack(table, row):
            first[key] = min(before, at, key=lambda n: str(rows[n]["evidence"]))
            continue
        raise ValueError(say_differently(file or table, repr("|".join(map(str, key))), before, at, count=_NUMBERED.get(table, "")))
    return [rows[at] for at in first.values()]
