"""A table whose one file would be too large for git services lies in parts, and the key of a row says in which one.

So one changed row changes one part, and a row that is added moves no other. The way back is slow on purpose: a table whose size
goes up and down around the limit is not divided and joined each time."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from typing import Any

from gungye_wiki.domain.model import SIDE_SPECS, TABLE_SPECS
from gungye_wiki.domain.table_files import DEEPEST, IN_PARTS, names_of

LIMIT = 8 * 1024 * 1024  # bytes of one file; GitHub warns at 50 MB and refuses 100
_KEYS = {table: ("row_key",) if "row_key" in columns else key for table, (columns, key) in {**TABLE_SPECS, **SIDE_SPECS}.items()}


def _detail_uid_column(table: str) -> str:
    for prefix in ("source", "node", "edge", "evidence", "chunk", "deleted_row"):
        if table.startswith(f"{prefix}_"):
            return f"{prefix}_uid"
    raise KeyError(f"no part key for table {table!r}")


def file_of_row(table: str, row: Mapping[str, Any], digits: int) -> str:
    """The name of the file of this row. What belongs to a row, as its evidence, goes by the key of that row: so lines that a merge has to
    settle with each other stand in one file."""
    if not digits:
        return table
    cols = _KEYS[table] if table in _KEYS else (_detail_uid_column(table),)
    key = "\0".join(str(row[column]) for column in cols)
    return f"{table}/{hashlib.sha256(key.encode('utf-8', 'surrogatepass')).hexdigest()[:digits]}"


def divided(table: str, rows: Iterable[tuple[Mapping[str, Any], str]], digits: int) -> dict[str, list[str]]:
    """Name -> the lines of that file, from the rows with their lines in the order of the table."""
    found: dict[str, list[str]] = {name: [] for name in names_of(table, digits)}
    for row, line in rows:
        found[file_of_row(table, row, digits)].append(line)
    return found


def laid_out(table: str, rows: Iterable[tuple[Mapping[str, Any], str]], now: int, dump_format: str) -> dict[str, list[str]]:
    """As `divided`, for the files that a write leaves. `now`: how finely the files that are there are divided."""
    rows = list(rows)
    size = sum(map(_size, (line for _, line in rows)))
    if dump_format not in IN_PARTS or (size < LIMIT // 4 if now else size <= LIMIT):
        return divided(table, rows, 0)
    for digits in range(max(now, 1), DEEPEST):
        files = divided(table, rows, digits)
        if max(sum(map(_size, lines)) for lines in files.values()) <= LIMIT:
            return files
    return divided(table, rows, DEEPEST)


def _size(line: str) -> int:
    return len(line.encode("utf-8", "surrogatepass")) + 1


def in_order(table: str, row: Mapping[str, Any]) -> tuple[Any, ...]:
    """By this the rows of all parts stand as in one file."""
    return tuple(row[column] for column in {**TABLE_SPECS, **SIDE_SPECS}[table][1])
