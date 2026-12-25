"""A table whose one file would be too large for git services lies in parts, and the key of a row says in which one.

So one changed row changes one part, and a row that is added moves no other."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from typing import Any

from kagkit.domain.model import SIDE_SPECS, TABLE_SPECS
from kagkit.domain.table_files import names_of

_KEYS = {table: ("row_key",) if "row_key" in columns else key for table, (columns, key) in {**TABLE_SPECS, **SIDE_SPECS}.items()}


def file_of_row(table: str, row: Mapping[str, Any], digits: int) -> str:
    """The name of the file of this row. What belongs to a row, as its evidence, goes by the key of that row: so lines that a merge has to
    settle with each other stand in one file."""
    if not digits:
        return table
    key = "\0".join(str(row[column]) for column in _KEYS[table])
    return f"{table}/{hashlib.sha256(key.encode('utf-8', 'surrogatepass')).hexdigest()[:digits]}"


def divided(table: str, rows: Iterable[tuple[Mapping[str, Any], str]], digits: int) -> dict[str, list[str]]:
    """Name -> the lines of that file, from the rows with their lines in the order of the table."""
    found: dict[str, list[str]] = {name: [] for name in names_of(table, digits)}
    for row, line in rows:
        found[file_of_row(table, row, digits)].append(line)
    return found


def in_order(table: str, row: Mapping[str, Any]) -> tuple[Any, ...]:
    """By this the rows of all parts stand as in one file."""
    return tuple(row[column] for column in {**TABLE_SPECS, **SIDE_SPECS}[table][1])
