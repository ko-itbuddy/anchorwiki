"""What a question to the work log needs beside the answer: single rows by their key, and which days the index has not seen."""

from __future__ import annotations

import json
import sqlite3
import zlib
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from contextlib import closing
from pathlib import Path
from typing import Any

import peewee as pw

from kagkit.adapters.store.opened import ask_in_cached, pad_in_bucket
from kagkit.adapters.system.change_time import changed_ns
from kagkit.adapters.codec.on_disk import files_in
from kagkit.adapters.store.rows import Writing
from kagkit.adapters.store.stored_text import unquoted
from kagkit.adapters.store.subtypes import hydrate
from kagkit.domain.model import Rows
from kagkit.domain.table_files import path_of, table_of

AT_ONCE = 500  # keys in one statement
SEEN = ".state/log-read.json"


_NODE, _REVIEW, _EDGE, _ATTR = (pw.Table(name) for name in ("node", "review", "edge", "node_attr"))


def _corrects(end: pw.Column, ids: list[str]) -> pw.Select:
    return _EDGE.select(_EDGE.c.src, _EDGE.c.dst).where((_EDGE.c.rel == "corrects") & end.in_(ids))


class LogRows:
    """Every statement goes through an index, so a question costs what it shows and not what the log holds."""

    def __init__(self, db_path: Path) -> None:
        self._path = db_path
        self._legacy_attrs: tuple[tuple[int, int, int], bool] | None = None

    def _asked(self, query: pw.Select) -> list[dict[str, Any]]:
        with unquoted(self._path), closing(sqlite3.connect(self._path)) as conn:
            cursor = Writing(conn).execute(query)
            names = [column[0] for column in cursor.description]
            return [dict(zip(names, row)) for row in cursor.fetchall()]

    def _by_key(self, query_of: Callable[[list[str]], pw.Select], keys: Iterable[str]) -> Iterator[dict[str, Any]]:
        for some in pw.chunked(sorted(set(keys)), AT_ONCE):
            yield from self._asked(query_of(some))

    def nodes(self, ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        """The rows with these ids; `attrs` holds their fields."""
        keys = sorted(set(ids))
        if not keys:
            return {}
        with unquoted(self._path), closing(sqlite3.connect(self._path)) as conn:
            st = self._path.stat()
            stamp = (st.st_ino, st.st_size, st.st_mtime_ns)
            if self._legacy_attrs is None or self._legacy_attrs[0] != stamp:
                cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(node)").fetchall()}
                self._legacy_attrs = (stamp, "attrs_json" in cols)
            if self._legacy_attrs[1]:
                raw = ask_in_cached(conn, "node", ("id", "type", "confidence", "attrs_json"), "id", keys, size=AT_ONCE)
                return {
                    str(nid): {"id": nid, "type": ntype, "confidence": conf, "attrs_json": attrs, "attrs": json.loads(attrs or "{}")}
                    for nid, ntype, conf, attrs in raw
                }
            raw_new = ask_in_cached(conn, "node", ("uid", "id", "type", "confidence"), "id", keys, size=AT_ONCE)
            uid_rows: list[tuple[int, dict[str, Any]]] = [
                (int(uid), {"id": nid, "type": ntype, "confidence": conf})
                for uid, nid, ntype, conf in raw_new
            ]
            if uid_rows:
                hydrate(conn, "node", uid_rows)
            return {str(n["id"]): {**n, "attrs": json.loads(n["attrs_json"] or "{}")} for _, n in uid_rows}

    def reviews(self, row_keys: Iterable[str]) -> Rows:
        found = Rows.empty()
        keys = sorted(set(row_keys))
        if not keys:
            found.set_table("review", [])
            return found
        with unquoted(self._path), closing(sqlite3.connect(self._path)) as conn:
            writer = Writing(conn)
            out: list[dict[str, Any]] = []
            for some in pw.chunked(keys, AT_ONCE):
                padded = pad_in_bucket(list(some), AT_ONCE)
                cursor = writer.execute(_REVIEW.select(pw.SQL("*")).where(_REVIEW.c.row_key.in_(padded)))
                names = [column[0] for column in cursor.description]
                out.extend(dict(zip(names, row)) for row in cursor.fetchall())
        found.set_table("review", out)
        return found

    def corrections(self, ids: Collection[str]) -> list[tuple[str, str]]:
        """(the new one, the one it corrects) for these lessons and all that hang together with them."""
        found: set[tuple[str, str]] = set()
        seen, new = set(ids), set(ids)
        if not new:
            return []
        with unquoted(self._path), closing(sqlite3.connect(self._path)) as conn:
            while new:
                keys = sorted(new)
                ties: set[tuple[str, str]] = set()
                for end_col in ("src", "dst"):
                    for src, dst in ask_in_cached(conn, "edge", ("src", "dst"), end_col, keys, extra_eq=("rel", "corrects"), size=AT_ONCE):
                        ties.add((str(src), str(dst)))
                found |= ties
                new = {i for tie in ties for i in tie} - seen
                seen |= new
        return sorted(found)

    def holding(self, field: str) -> dict[str, str]:
        """Row -> what it says in this field, for the rows that have it."""
        query = _ATTR.select(_ATTR.c.node_id, _ATTR.c.val).where(_ATTR.c.field == field)
        return {str(row["node_id"]): str(row["val"]) for row in self._asked(query)}


def _state_of(file: Path) -> list[int]:
    now = file.stat()
    # A disk that does not tell the last one is asked for the content.
    return [now.st_size, now.st_mtime_ns, changed_ns(file, now) or zlib.crc32(file.read_bytes())]


def states(folder: Path) -> dict[str, list[int]]:
    """Day of a log -> what the disk says of its file, without opening it where that is enough."""
    return {p.name: _state_of(p) for p in sorted(folder.glob("*.md")) if p.is_file()}


def keep_seen(kb_dir: Path, folder: Path, before: Mapping[str, list[int]], rows: Path, left_out: Mapping[str, list[int]],
              lessons: Mapping[str, str]) -> None:
    """After an index: every day that did not change meanwhile, with the numbers of the lines that were left out. `lessons`: source of lessons -> the
    state of its files as they were read."""
    days = {day: [state, left_out.get(day, [])] for day, state in states(folder).items() if before.get(day) == state}
    file = kb_dir / SEEN
    file.parent.mkdir(exist_ok=True)
    new = file.with_suffix(".tmp")
    new.write_text(json.dumps({"rows": _nodes(rows), "days": days, "lessons": dict(lessons)}), encoding="utf-8")
    new.replace(file)


def lessons_read(kb_dir: Path) -> dict[str, str]:
    """Source of lessons -> the state of its files when an index of this computer read them last."""
    try:
        return {str(name): str(state) for name, state in json.loads((kb_dir / SEEN).read_text(encoding="utf-8"))["lessons"].items()}
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        return {}


def _nodes(rows: Path) -> dict[str, list[int]]:
    return {path_of(name): _state_of(path) for name, path in files_in(rows).items() if table_of(name).startswith("node") and path.is_file()}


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
