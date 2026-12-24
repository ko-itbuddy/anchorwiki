"""When a row was written and last changed: lines beside the rows, in the table `row_time`."""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Iterable, Mapping
from datetime import datetime, timezone, tzinfo
from functools import lru_cache
from typing import Any

from kagkit.domain.model import INT_COLUMNS, SIDE_SPECS, Rows
from kagkit.domain.row_hash import content_key, key_as_said, row_key_for_row
from kagkit.domain.signs import is_hex, is_number
from kagkit.domain.source_date import EXACT, UNKNOWN

_FORMAT = "%Y-%m-%dT%H:%M:%SZ"  # UTC, whole seconds: the order of the texts is the order of the times


def _is_said(value: str) -> bool:
    """A number in front: another way to work it out than `said_by`."""
    way, colon, digest = value.rpartition(":")
    return is_hex(digest, 16) and (not colon or is_number(way))


# Git keeps the lines of both sides of a merge. A bare repository, as a server has, does not read this file.
# Reviews are only ever added, so git may keep the lines of both sides by itself. Not those of evidence: a line that a person has
# taken out would come back.
MERGE_ATTRIBUTES = "".join(f"{table}.sql merge=union\n" for table in (*SIDE_SPECS, "review"))


# Not the key of a row. That this line is there says that git has nothing more to tell about the rows: their
# history was read, or each had a time from its first write. Its `updated_at` is the newest commit date that
# a migration wrote as a time: up to then a time is that of a commit, after it that of a write.
SINCE = "kb:times_since"


def with_merge_attributes(text: str) -> str:
    """The content of a `.gitattributes` with what is missing of ours."""
    lines = text.splitlines()
    return "\n".join([*lines, *(line for line in MERGE_ATTRIBUTES.splitlines() if line not in lines)]) + "\n"


def as_text(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime(_FORMAT)


def shown(text: str, zone: tzinfo | None = None) -> str:
    """A stored time for a person: the clock of `zone`, else of this computer, with its offset, "2026-12-23 13:05 +09:00"."""
    if not _is_time(text):
        return text or "an unknown time"
    there = datetime.fromisoformat(text).astimezone(zone).isoformat(sep=" ", timespec="minutes")
    return f"{there[:16]} {there[16:]}"


@lru_cache(maxsize=4096)  # one run stamps many rows with one time
def _is_time(value: str) -> bool:
    try:
        return f"{datetime.strptime(value, _FORMAT).isoformat()}Z" == value
    except ValueError:
        return False
    return True


def line_problem(table: str, row: dict[str, Any]) -> str:
    """Why this is no line of a side table ("" = it is one). Never repeats a value: a reason is free text."""
    columns, key = SIDE_SPECS[table]
    if tuple(row) != columns:
        return f"the columns are not {', '.join(columns)}"
    if not all(row[c] and isinstance(row[c], int if c in INT_COLUMNS else str) for c in key):
        return f"{' and '.join(key)} must not be empty"
    for column in columns:
        value = row[column]
        if value is None or column in key:
            continue
        if column.endswith("_at") and not (isinstance(value, str) and _is_time(value)):
            return f"{column} is no time like 2026-01-31T09:30:00Z"
        if column == "said" and not (isinstance(value, str) and _is_said(value)):
            return f"{column} is no hash of a content"
    return ""


# Copies and pointers of an original have its time, reviews and migrations a time of their own.
TIMED_TABLES = ("source", "node", "edge", "concept", "concept_rel", "term", "node_concept", "chunk_node")
COMMIT_DATE = "commit_date"  # a third way to know a time, beside those of `source_date`
Line = dict[str, Any]
Lines = Mapping[str, list[Line]]  # row key -> its lines: one, or more after a merge


def by_key(lines: Iterable[Line]) -> dict[str, list[Line]]:
    found: dict[str, list[Line]] = {}
    for line in lines:
        found.setdefault(line["row_key"], []).append(line)
    return found


def newest_of(lines: Iterable[Line]) -> str:
    """The latest moment that some row was written, "" when none is known."""
    return max((x[c] for x in lines if x["row_key"] != SINCE for c in ("created_at", "updated_at") if x[c] is not None), default="")


def said_by(table: str, row: Line, evidence: Iterable[Line]) -> str:
    """Tells one content of a row from another, in the sense of a review: not who wrote it, how sure it is,
    or where the same text stands by now. It lies in the dumps: another way to work it out needs a prefix."""
    parts = [content_key(table, row), *sorted(content_key("evidence", e) for e in evidence)]
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:16]


def settle(key: str, lines: Iterable[Line], said: str | None) -> Line:
    """The one line of a row that says `said`. Neither the order of the lines nor repeats matter.

    `updated_at` belongs to the content it was written for: that of another content is not known here.
    """
    lines = list(lines)
    created = [x["created_at"] for x in lines if x["created_at"] is not None]
    updated = [x["updated_at"] for x in lines if x["updated_at"] is not None and x["said"] == said]
    return _line(key, min(created, default=None), max(updated, default=None), said)


def _line(key: str, created: str | None, updated: str | None, said: str | None) -> Line:
    return {"row_key": key, "created_at": created, "updated_at": updated, "said": said}


def evidence_by_key(rows: Rows) -> dict[str, list[Line]]:
    found: dict[str, list[Line]] = {}
    for item in rows.table("evidence"):
        found.setdefault(str(item["row_key"]), []).append(item)
    return found


def times_of(rows: Rows, times: Lines, keys: Collection[str] | None = None) -> dict[str, Line]:
    """Row key -> its settled line, for the rows of `keys` (None = all) that have one."""
    evidence = evidence_by_key(rows)
    return {
        key: settle(key, times[key], said_by(table, row, evidence.get(key, ())))
        for table in TIMED_TABLES for row in rows.table(table)
        if (key := key_as_said(table, row)) in times and (keys is None or key in keys)
    }


def timed_keys(rows: Rows) -> list[str]:
    return [row_key_for_row(table, row) for table in TIMED_TABLES for row in rows.table(table)]


def lines_from_history(rows: Rows, times: Lines, known: Mapping[str, tuple[str | None, str | None]] | None) -> dict[str, Line]:
    """`known`: row key -> when it was created and last changed, by commits; None = the history was not read.

    The rows can have lines in `times` already, when a migration was stopped: what these tell stays.
    """
    evidence, lines, told = evidence_by_key(rows), times_of(rows, times), []
    if known is None:
        return lines
    for table in TIMED_TABLES:
        for row in rows.table(table):
            key = row_key_for_row(table, row)
            if key not in known:
                continue
            line = lines.get(key) or _line(key, None, None, said_by(table, row, evidence.get(key, ())))
            created, updated = (line[c] or at for c, at in zip(("created_at", "updated_at"), known[key], strict=True))
            if created and updated:
                created = min(created, updated)  # clocks of two computers: what says something then exists then
            told += [at for at, had in ((created, line["created_at"]), (updated, line["updated_at"])) if at and at != had]
            lines[key] = _line(key, created, updated, line["said"])
    return {SINCE: _line(SINCE, None, max(told, default=None), None), **lines}


def precision(at: str | None, times: Lines) -> str:
    """How `at`, a time of a row, is known."""
    return precision_since(at, since_of(times))


def since_of(times: Lines) -> str | None:
    """The newest commit date that a migration wrote as a time."""
    return settle(SINCE, times.get(SINCE, ()), None)["updated_at"]


def precision_since(at: str | None, since: str | None) -> str:
    if at is None:
        return UNKNOWN
    return COMMIT_DATE if since and at <= since else EXACT


def stamp(
    stored: Rows, new: Rows, times: Lines, now: datetime, moved: Mapping[str, Collection[str]] | None = None,
    restored: Mapping[str, tuple[str | None, str | None]] | None = None,
) -> dict[str, Line]:
    """The lines that belong beside `new`, which takes the place of `stored`: one for each row.

    `moved`: the key of a row -> the keys it had before; its times go along. `restored`: the key of a row
    that comes back -> when it was created and last changed; None stays unknown. A row without a line has
    unknown times and stays so until it changes. A line whose row is gone goes too. The content is
    hashed only where it can matter, for most rows of a write are the stored ones.
    """
    at = as_text(now)
    moved, restored = moved or {}, restored or {}
    cited, cites = evidence_by_key(stored), evidence_by_key(new)
    before = {row_key_for_row(t, r): (t, r) for t in TIMED_TABLES for r in stored.table(t)}

    def carried(key: str) -> list[Line]:
        """What is known of the stored row `key`, by the content it has there."""
        return [settle(key, times[key], said_by(*before[key], cited.get(key, ())))] if key in times else []

    lines: dict[str, Line] = {SINCE: settle(SINCE, times[SINCE], None)} if SINCE in times else {}
    for table in TIMED_TABLES:
        for row in new.table(table):
            key = row_key_for_row(table, row)
            old = before.get(key)
            earlier = [k for k in moved.get(key, ()) if k in before]
            unchanged = not earlier and old is not None and old[1] == row and cited.get(key) == cites.get(key)
            if unchanged:
                if key in times:
                    lines[key] = times[key][0] if len(times[key]) == 1 else carried(key)[0]
                continue
            said = said_by(table, row, cites.get(key, ()))
            if earlier:
                known = [line for k in (*earlier, *([key] if old else [])) for line in carried(k)]
                if known:
                    lines[key] = settle(key, [{**line, "said": said} for line in known], said)
            elif old is None and key in restored:
                lines[key] = _line(key, *restored[key], said)
            elif old is None:
                lines[key] = _line(key, at, at, said)
            elif said_by(table, old[1], cited.get(key, ())) != said:
                created = settle(key, times.get(key, ()), said)["created_at"]
                # A clock that was set back must not make a change older than the row.
                lines[key] = _line(key, created, max(at, created or at), said)
            elif key in times:
                lines[key] = carried(key)[0]
    if SINCE not in lines and all(k in lines and lines[k]["created_at"] for k in timed_keys(new)):
        lines[SINCE] = _line(SINCE, None, None, None)
    return lines
