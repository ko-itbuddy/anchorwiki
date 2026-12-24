"""What a question to the work log needs beside the answer: single rows by their key, and which days the index has not seen."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Iterable, Iterator, Mapping
from contextlib import closing
from pathlib import Path
from typing import Any

from kagkit.adapters.store.stored_text import unquoted
from kagkit.domain.model import Rows

AT_ONCE = 500  # keys in one statement
SEEN = ".state/log-read.json"


class LogRows:
    """Every statement goes through an index, so a question costs what it shows and not what the log holds."""

    NODES = "SELECT id, type, confidence, attrs_json FROM node WHERE id IN ({})"
    REVIEWS = "SELECT * FROM review WHERE row_key IN ({})"
    CORRECTS = "SELECT src, dst FROM edge WHERE rel = 'corrects' AND src IN ({})"
    CORRECTED = "SELECT src, dst FROM edge WHERE rel = 'corrects' AND dst IN ({})"
    HOLDING = "SELECT node_id, val FROM node_attr WHERE field = ?"
    NAMED = "SELECT node_id FROM node_attr WHERE field = ? AND val = ?"

    def __init__(self, db_path: Path) -> None:
        self._path = db_path

    def _by_key(self, statement: str, keys: Iterable[str]) -> Iterator[dict[str, Any]]:
        wanted = sorted(set(keys))
        with unquoted(self._path), closing(sqlite3.connect(self._path)) as conn:
            conn.row_factory = sqlite3.Row
            for at in range(0, len(wanted), AT_ONCE):
                some = wanted[at:at + AT_ONCE]
                yield from map(dict, conn.execute(statement.format(", ".join("?" * len(some))), some).fetchall())

    def nodes(self, ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        """The rows with these ids; `attrs` holds their fields."""
        return {str(n["id"]): {**n, "attrs": json.loads(n["attrs_json"] or "{}")} for n in self._by_key(self.NODES, ids)}

    def reviews(self, row_keys: Iterable[str]) -> Rows:
        found = Rows.empty()
        found.set_table("review", list(self._by_key(self.REVIEWS, row_keys)))
        return found

    def corrections(self, ids: Collection[str]) -> list[tuple[str, str]]:
        """(the new one, the one it corrects) for these lessons and all that hang together with them."""
        found: set[tuple[str, str]] = set()
        seen, new = set(ids), set(ids)
        while new:
            ties = {(str(e["src"]), str(e["dst"])) for s in (self.CORRECTS, self.CORRECTED) for e in self._by_key(s, new)}
            found |= ties
            new = {i for tie in ties for i in tie} - seen
            seen |= new
        return sorted(found)

    def holding(self, field: str) -> dict[str, str]:
        """Row -> what it says in this field, for the rows that have it."""
        with unquoted(self._path), closing(sqlite3.connect(self._path)) as conn:
            return {str(i): str(v) for i, v in conn.execute(self.HOLDING, (field,))}

    def named(self, field: str, value: str) -> set[str]:
        with unquoted(self._path), closing(sqlite3.connect(self._path)) as conn:
            return {str(i) for (i,) in conn.execute(self.NAMED, (field, value))}


def _state_of(file: Path) -> list[int]:
    now = file.stat()
    return [now.st_size, now.st_mtime_ns, now.st_ctime_ns]


def states(folder: Path) -> dict[str, list[int]]:
    """File -> what the disk says of it, without opening it: the days of a log, or the files that hold the rows."""
    return {p.name: _state_of(p) for p in sorted(folder.glob("*")) if p.suffix in (".md", ".sql") and p.is_file()}


def keep_seen(kb_dir: Path, folder: Path, before: Mapping[str, list[int]], rows: Path, left_out: Mapping[str, list[int]]) -> None:
    """After an index: every day that did not change meanwhile, with the numbers of the lines that were left out."""
    days = {day: [state, left_out.get(day, [])] for day, state in states(folder).items() if before.get(day) == state}
    file = kb_dir / SEEN
    file.parent.mkdir(exist_ok=True)
    new = file.with_suffix(".tmp")
    new.write_text(json.dumps({"rows": _nodes(rows), "days": days}), encoding="utf-8")
    new.replace(file)


def _nodes(rows: Path) -> dict[str, list[int]]:
    return {name: state for name, state in states(rows).items() if name.startswith("node")}


def not_seen(kb_dir: Path, folder: Path, rows: Path) -> tuple[list[str], list[str]]:
    """The days that the index has not seen as they are now, and `day:number` of the lines that it left out of the others.

    When the rows changed in another way than by an index, every day counts as not seen.
    """
    try:
        seen = json.loads((kb_dir / SEEN).read_text(encoding="utf-8"))
        known = {str(day): (list(state), [int(n) for n in numbers]) for day, (state, numbers) in seen["days"].items()}
        if seen["rows"] != _nodes(rows):
            known = {}
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        known = {}
    new, left = [], []
    for day, state in states(folder).items():
        if day in known and known[day][0] == state:
            left += [f"{day}:{number}" if number else day for number in known[day][1]]
        else:
            new.append(day)
    return new, left
