"""Rows that stand twice in a dump. Dumps are sorted, so that happens only where a merge kept the lines of both sides."""

from __future__ import annotations

from typing import Any

from gungye_wiki.domain.model import row_pk_tuple
from gungye_wiki.domain.table_files import path_of

OUT_OF_ORDER = "rows not strictly sorted by PK; this puts them in order: uv run scripts/update.py --kb <dir>"


def _from_a_pack(table: str, row: dict[str, Any]) -> bool:
    return table == "term" and str(row["evidence"]).startswith("pack:")


def say_differently(file: str, what: str, before: int, at: int) -> str:
    """`file`: its name (`domain/table_files.py`). `before`, `at`: two lines, counted from 0."""
    return (
        f"{path_of(file)}: lines {before + 1} and {at + 1} are both {what} and say different things, "
        "as after a merge that kept both sides. While the merge is not committed, uv run scripts/migrate.py --merge --kb <dir> shows both; "
        "else merge again with git merge --no-commit, on a new branch from the commit before it, and run that")


class LineOrder:
    """What is wrong with the place of each line in one file, asked line after line."""

    def __init__(self, table: str) -> None:
        self._table = table
        self._last: tuple[Any, ...] | None = None
        self._keys: set[tuple[Any, ...]] | None = None  # of all lines so far, from the first on that is out of order

    def fault(self, rows: list[dict[str, Any]]) -> str:
        """Of the last one of `rows`, which are those of the lines so far; "" where it is right."""
        key, last = row_pk_tuple(self._table, rows[-1]), self._last
        self._last = key
        if self._keys is None:
            if last is None or key > last:
                return ""
            self._keys = {row_pk_tuple(self._table, row) for row in rows[:-1]}
        if key in self._keys:
            return "this row stands in an earlier line too; the next command that writes keeps it once"
        self._keys.add(key)
        return "" if last is None or key > last else OUT_OF_ORDER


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
        raise ValueError(say_differently(file or table, repr("|".join(map(str, key))), before, at))
    return [rows[at] for at in first.values()]
