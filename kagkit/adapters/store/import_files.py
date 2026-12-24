"""Brings the living database up to the SQL files: a file is opened when somebody else changed it, and only its new lines are read.

The files depend on each other: a line of `deleted_row` hides rows of all others, and a merge can leave a key or a number twice. So
the short way, a changed file by itself, is taken only while the lines that SQLite writes were the lines of the files (`SAME`), and it
proves at its end that they are again. Whatever is unusual makes it step aside: then the whole way reads all files. That one alone
refuses files, so there is one place that says what is wrong with them. No command uses this module yet.
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from contextlib import AbstractContextManager, ExitStack, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kagkit.adapters.store import dump_lines
from kagkit.adapters.store.file_tables import TIME_LINE, keep_stamps
from kagkit.adapters.store.living import SAME, Damaged, LivingDatabase, drop_old_words, fits, note_taken_out, put_sum
from kagkit.adapters.store.models import MODELS
from kagkit.adapters.store.rows import Writing, add, note, take
from kagkit.adapters.store.sqlite_store import content_hash
from kagkit.adapters.store.stamps import Found, clock_at, kept, look, migrations, state_of, still
from kagkit.adapters.store.sync import IN, Change, apply, js
from kagkit.domain import tsid
from kagkit.domain.derived import compute_fingerprint
from kagkit.domain.model import SIDE_SPECS, TABLE_ORDER, TABLE_SPECS, Rows, row_pk_tuple
from kagkit.domain.record_date import RowTimes, all_times
from kagkit.domain.row_hash import format_row_key, parse_row_key
from kagkit.domain.row_time import SINCE, TIMED_TABLES, by_key, since_of
from kagkit.domain.row_uids import COLUMN as UID
from kagkit.domain.row_uids import NUMBERED

Row = dict[str, Any]
ORDER = {**{t: TABLE_SPECS[t][1] for t in TABLE_ORDER}, "note": SIDE_SPECS["note"][1], "row_time": ("row_key", "rowid")}
STORED_AS = {"row_time": "time_line"}  # the lines of this file stand in a table of their own; `row_time` holds what they come to
_REFUSED = (sqlite3.IntegrityError, OverflowError, ValueError)  # by SQLite, or by who reads the JSON of a row


class _Changed(Exception):
    """A file is another one than when it was read."""


class Aside(Exception):
    """This change is nothing for the short way. The text says why; no user sees it."""


@dataclass(frozen=True)
class Everything:
    """What the whole way begins with: the content of every file, and its stamps."""

    found: Found
    contents: Mapping[str, bytes]


Whole = Callable[[Writing, Everything], bool]  # fills or changes the rows; whether SQLite writes the lines of all files then


class FileImport:
    """`reading`: holds the files as one write left them, shared with other readers. `whole` reads all files into the open
    transaction, which begins with foreign keys off."""

    def __init__(self, database: LivingDatabase, files: Path, reading: Callable[[], AbstractContextManager[Any]], whole: Whole) -> None:
        self._database, self._files, self._reading, self._whole = database, files, reading, whole
        self._clock = clock_at(files.parent / ".state" / "dumps.lock")

    def bring_up(self) -> str:
        """Returns what was done: "same", "changed" (the short way) or "whole"."""
        with self._reading():
            return str(self._database.even_when_damaged(self._up))

    def _up(self) -> str:
        if self._database.agrees_with(self._files):
            self._database.clean()
            return "same"
        for _ in range(2):  # the lock keeps out who asks for it; git and an editor do not
            with suppress(_Changed):
                return self._once()
        raise ValueError(f"the files in {self._files} are being changed while they are read; run this again when that has ended")

    def _once(self) -> str:
        with suppress(Aside, *_REFUSED), ExitStack() as unit:
            db = self._database.begin(unit)
            conn = db.connection()
            usable = self._database.says(conn)[0] == self._database.made_by
            known = kept(conn) if usable else {}  # only now: another process may have been faster
            found = look(self._files, known, self._clock, migrations(self._files))
            if known and not found.changed:
                if found.stamps != known:
                    keep_stamps(db, found.stamps)
                    put_sum(conn)
                with self._database.ready(unit, db):
                    return "same"
            if not usable:
                raise Aside("no database of this program")
            if not fits(conn.serialize()):
                raise Damaged(str(self._database.path))
            ShortWay(db, self._database).go(found)
            return self._end(unit, db, found, True, "changed")
        with ExitStack() as unit:
            db = self._database.begin(unit, checks=False)
            contents = {name: found.contents[name] if name in found.contents else self._read(name) for name in found.stamps}
            return self._end(unit, db, found, self._whole(db, Everything(found, contents)), "whole")

    def _read(self, name: str) -> bytes:
        return (self._files.parent / name if "." in name else self._files / f"{name}.sql").read_bytes()

    def _end(self, unit: ExitStack[bool | None], db: Writing, found: Found, same: bool, done: str) -> str:
        """The last step. The stamps are those of what was read, or everything is taken back."""
        if not still(self._files, found.stamps, migrations(self._files)):
            raise _Changed
        conn = db.connection()
        since = since_of(by_key(_lines_of_times(conn, [SINCE])))
        self._database.note_state(db, compute_fingerprint(self._database.pack.raw_fingerprint, state_of(found.stamps)), RowTimes(since, {}))
        if same:
            note(db, {SAME: "1"})
        keep_stamps(db, found.stamps)
        put_sum(conn)
        with self._database.ready(unit, db):
            return done


class ShortWay:
    """The changed files alone. `Aside`, or what SQLite refuses, and the caller takes everything back."""

    def __init__(self, db: Writing, database: LivingDatabase) -> None:
        self._db, self._conn, self._pack = db, db.connection(), database.pack

    def go(self, found: Found) -> None:
        conn = self._conn
        if conn.execute("SELECT 1 FROM build_info WHERE key = ?", (SAME,)).fetchone() is None:
            raise Aside("the lines of the files were not those of SQLite before")
        if found.gone:
            raise Aside("a file is gone")
        if odd := [name for name in found.contents if name not in ORDER]:
            raise Aside(f"it says what other files mean: {odd[0]}")
        files, new, gone = {}, {}, {}
        for table, data in found.contents.items():
            try:
                files[table] = dump_lines.lines_in(table, data)
                was = lines_in_database(conn, table)
                changed = dump_lines.changed(files[table], was)
                new[table] = list(dump_lines.take(table, changed.new))
                gone[table] = list(dump_lines.take(table, enumerate(changed.gone, 1)))
            except ValueError as exc:
                raise Aside(str(exc)) from exc
        self._look_at_names(new)
        self._look_at_numbers(new, gone)
        change = Change(takes_out=any(gone.values()))
        for table in (t for t in new if t in TABLE_SPECS):
            change.rows[table] = {t.uid: t.row for t in new[table] if t.uid is not None}
            change.gone[table] = {t.uid for t in gone[table] if t.uid is not None} - change.rows[table].keys()
        if len(change):
            apply(self._db, self._pack, change)
        self._put_notes(new.get("note", []), gone.get("note", []))
        self._put_times(new, gone)
        if conn.execute("SELECT 1 FROM pragma_foreign_key_check LIMIT 1").fetchone():
            raise Aside("a reference to nothing")
        for table, lines in files.items():
            if lines != lines_in_database(conn, table):
                raise Aside(f"the lines of {table} are in another order, or one stands there twice")
        if change.takes_out:
            drop_old_words(self._db)
            note_taken_out(self._db)
        note(self._db, {"content_hash": content_hash(conn)})

    def _look_at_names(self, new: Mapping[str, list[dump_lines.Taken]]) -> None:
        """A row whose key was deleted is hidden or comes back, as the lines of `deleted_row` say, and its evidence and reviews too."""
        keys = [t.row["row_key"] if table in NUMBERED else format_row_key(table, row_pk_tuple(table, t.row))
                for table, taken in new.items() if table in TABLE_SPECS for t in taken]
        if keys and self._conn.execute(f"SELECT 1 FROM gone WHERE row_key {IN} LIMIT 1", (js(keys),)).fetchone():
            raise Aside("a row with the key of a deleted one")

    def _look_at_numbers(self, new: Mapping[str, list[dump_lines.Taken]], gone: Mapping[str, list[dump_lines.Taken]]) -> None:
        """Every row has a number of its own, whatever its table is."""
        come = {table: [t.uid for t in taken] for table, taken in new.items() if table in TABLE_SPECS}
        if any(count > 1 for count in Counter(uid for uids in come.values() for uid in uids).values()):
            raise Aside("a number twice")
        for table, uids in come.items():
            own = {t.uid for t in gone[table]}
            other = js(uid for uid in uids if uid not in own)
            if any(self._conn.execute(f"SELECT 1 FROM {t} WHERE uid {IN} LIMIT 1", (other,)).fetchone() for t in TABLE_ORDER) or any(
                    self._conn.execute(f"SELECT 1 FROM {t} WHERE uid {IN} LIMIT 1", (js(uids),)).fetchone() for t in TABLE_ORDER if t != table):
                raise Aside("a number that another row has")

    def _put_notes(self, new: Iterable[dump_lines.Taken], gone: Iterable[dump_lines.Taken]) -> None:
        take(self._db, MODELS["note"], {t.uid for t in gone})
        add(self._db, MODELS["note"], ((t.uid, *(t.row[c] for c in SIDE_SPECS["note"][0])) for t in new))

    def _put_times(self, new: Mapping[str, list[dump_lines.Taken]], gone: Mapping[str, list[dump_lines.Taken]]) -> None:
        """The lines of the changed keys, and what the lines of each row come to whose line, content or evidence is another one."""
        both = {t: [x.row for x in (*new.get(t, ()), *gone.get(t, ()))] for t in (*TIMED_TABLES, "evidence", "row_time")}
        touched = {row["row_key"] for row in both["row_time"]}
        if touched:
            columns = SIDE_SPECS["row_time"][0]
            left = Counter(tuple(row[c] for c in columns) for row in _lines_of_times(self._conn, touched))
            left.subtract(tuple(t.row[c] for c in columns) for t in gone["row_time"])
            left.update(tuple(t.row[c] for c in columns) for t in new["row_time"])
            take(self._db, TIME_LINE, touched, "row_key")
            add(self._db, TIME_LINE, sorted(left.elements(), key=repr))
        keys = touched | {row["row_key"] for row in both["evidence"]} | {
            format_row_key(t, row_pk_tuple(t, row)) for t in TIMED_TABLES for row in both[t]}
        rows, numbers = _rows_with_evidence(self._conn, keys)
        dates = all_times(rows, by_key(_lines_of_times(self._conn, keys))).rows
        take(self._db, MODELS["row_time"], numbers.values())
        add(self._db, MODELS["row_time"], ((numbers[key], line[0], line[1], int(line[2])) for key, line in dates.items() if line))


def _lines_of_times(conn: sqlite3.Connection, keys: Iterable[str]) -> list[Row]:
    columns = SIDE_SPECS["row_time"][0]
    return [dict(zip(columns, r)) for r in conn.execute(f"SELECT {', '.join(columns)} FROM time_line WHERE row_key {IN}", (js(keys),))]


def _rows_with_evidence(conn: sqlite3.Connection, keys: Iterable[str]) -> tuple[Rows, dict[str, int]]:
    """The rows of these keys that have times, with their evidence, and the numbers of the rows by key."""
    rows, wanted = Rows.empty(), js(keys)
    numbers = {key: uid for key, uid in conn.execute(f"SELECT row_key, uid FROM item WHERE row_key {IN}", (wanted,)) if parse_row_key(key)[0] in TIMED_TABLES}
    for table in (*TIMED_TABLES, "evidence"):
        columns = TABLE_SPECS[table][0]
        at, given = ("row_key", wanted) if table == "evidence" else ("uid", js(uid for key, uid in numbers.items() if parse_row_key(key)[0] == table))
        rows.set_table(table, [dict(zip(columns, r)) for r in conn.execute(f"SELECT {', '.join(columns)} FROM {table} WHERE {at} {IN}", (given,))])
    return rows, numbers


def lines_in_database(conn: sqlite3.Connection, table: str) -> list[str]:
    """The lines of a file as SQLite writes them for what it holds."""
    columns = dump_lines.COLUMNS[table]
    found = conn.execute(f"SELECT {', '.join(columns)} FROM {STORED_AS.get(table, table)} ORDER BY {', '.join(ORDER[table])}")
    if columns[-1] != UID:
        return dump_lines.lines_of(table, (dict(zip(columns, r)) for r in found))
    return dump_lines.lines_of(table, ({**dict(zip(columns, r)), UID: tsid.to_text(r[-1])} for r in found))
