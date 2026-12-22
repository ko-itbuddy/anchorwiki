"""When a row was written, changed and deleted: lines beside the rows, in the table `row_time`."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from kagkit.domain.model import SIDE_SPECS

_FORMAT = "%Y-%m-%dT%H:%M:%SZ"  # UTC, whole seconds: the order of the texts is the order of the times
_SHAPE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")

# Git keeps the lines of both sides of a merge, on a server as well: it needs this file, no setting.
MERGE_ATTRIBUTES = "".join(f"{table}.sql merge=union\n" for table in SIDE_SPECS)


def as_text(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime(_FORMAT)


def _is_time(value: Any) -> bool:
    if not isinstance(value, str) or not _SHAPE.fullmatch(value):
        return False
    try:
        datetime.strptime(value, _FORMAT)
    except ValueError:
        return False
    return True


def line_problem(table: str, row: dict[str, Any]) -> str:
    """Why this is no line of a side table ("" = it is one). Never repeats a value: a reason is free text."""
    columns, key = SIDE_SPECS[table]
    if tuple(row) != columns:
        return f"the columns are not {', '.join(columns)}"
    if not all(isinstance(row[c], str) and row[c] for c in key):
        return f"{' and '.join(key)} must not be empty"
    for column in columns:
        value = row[column]
        if value is None or column in key:
            continue
        if column.endswith("_at") and not _is_time(value):
            return f"{column} is no time like 2026-01-31T09:30:00Z"
        if column == "after_round" and (isinstance(value, bool) or not isinstance(value, int)):
            return f"{column} is no number"
        if column == "reason" and not isinstance(value, str):
            return f"{column} is no text"
    return ""
