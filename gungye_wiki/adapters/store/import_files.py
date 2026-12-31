"""Brings the living database up to the SQL files: a file is opened when somebody else changed it, and only its new lines are read.

The files depend on each other: a line of `deleted_row` hides rows of all others, and a merge can leave a key or a number twice. So
the short way, a changed file by itself, is taken only while the lines that SQLite writes were the lines of the files (`SAME`), and it
proves at its end that they are again. Whatever is unusual makes it step aside: then the whole way reads all files. That one alone
refuses files, and it reads them as the codec does, so there is one place that says what is wrong with them.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import AbstractContextManager, ExitStack, suppress
from pathlib import Path
from typing import Any

import peewee as pw

from gungye_wiki.adapters.codec import compression
from gungye_wiki.adapters.codec.sqldump import _encoded, state_in
from gungye_wiki.adapters.codec.with_git import refuse_gone
from gungye_wiki.adapters.store import dump_lines
from gungye_wiki.adapters.store.file_tables import GONE, TIME_LINE, keep_stamps
from gungye_wiki.adapters.store.living import FORM_ERRORS, SAME, BeingChanged, Damaged, LivingDatabase, NotLiving, end_rows, fits, note_taken_out, put_sum, says_same
from gungye_wiki.adapters.store.local_text import TABLE as PASSAGES, held_texts, with_text
from gungye_wiki.adapters.store.models import MODELS
from gungye_wiki.adapters.store.opened import ask, ask_chunked, ask_in_cached, chunks_of, numbered, told
from gungye_wiki.adapters.store.read_models import VIEW
from gungye_wiki.adapters.store.refused import any_refused, refused_in
from gungye_wiki.adapters.store.rows import Writing, add, note, take
from gungye_wiki.adapters.store.stamps import DUMP_POLICY, EMPTY, LOCAL_PASSAGES, Found, Stamp, clock_at, kept, look, migrations, state_of, still, with_passages
from gungye_wiki.adapters.store.stored_text import unquoted
from gungye_wiki.adapters.store.sync import Change, apply
from gungye_wiki.domain import tsid
from gungye_wiki.domain.derived import compute_fingerprint
from gungye_wiki.domain.disclosure import needs_newer
from gungye_wiki.domain.model import OPTIONAL_COLUMNS, SIDE_SPECS, TABLE_ORDER, TABLE_SPECS, DumpState, Rows, normalize_row, row_pk_tuple, without_empty
from gungye_wiki.domain.record_date import RowTimes, all_times
from gungye_wiki.domain.removal import Deletions, take_out
from gungye_wiki.domain.row_hash import format_row_key, parse_row_key
from gungye_wiki.domain.row_time import SINCE, TIMED_TABLES, by_key, line_problem as side_problem, since_of
from gungye_wiki.domain.row_uids import COLUMN as UID
from gungye_wiki.domain.stale_note import note_lines, note_number, note_problem
from gungye_wiki.domain.table_files import by_table, digits_of, path_of, table_of
from gungye_wiki.domain.table_parts import divided

Row = dict[str, Any]
ORDER = {**{t: TABLE_SPECS[t][1] for t in TABLE_ORDER}, "note": SIDE_SPECS["note"][1], "row_time": ("row_key", "rowid")}
READ_FROM: dict[str, Any] = {**VIEW, "note": MODELS["note"], "row_time": TIME_LINE}  # the table `row_time` holds what the lines of its file come to
_REFUSED = (sqlite3.IntegrityError, OverflowError, ValueError)  # by SQLite, or by who reads the JSON of a row


class _Changed(Exception):
    """A file is another one than when it was read."""


class Aside(Exception):
    """This change is nothing for the short way. The text says why; no user sees it."""


class FileImport:
    """`reading`: holds the files as one write left them, shared with other readers."""

    def __init__(
        self, database: LivingDatabase, files: Path, reading: Callable[[], AbstractContextManager[Any]], dump_format: str = dump_lines.WITH_TEXT,
    ) -> None:
        self.database, self._files, self._reading, self.dump_format = database, files, reading, dump_format
        self.clock = clock_at(files.parent / ".state" / "dumps.lock")

    def bring_up(self) -> str:
        """Returns what was done: "same", "changed" (the short way) or "whole"."""
        with self._reading(), unquoted(self.database.path):
            return str(self.database.even_when_damaged(self._up))

    def up_to_date(self) -> AbstractContextManager[sqlite3.Connection]:
        return self.database.up_to_date(self._files, self._reading, self.bring_up)

    def _up(self) -> str:
        if self.database.agrees_with(self._files):
            self.database.clean()
            return "same"
        for _ in range(2):  # the lock keeps out who asks for it; git and an editor do not
            with suppress(_Changed):
                return self._once()
        raise BeingChanged(f"the files in {self._files} are being changed while they are read; run this again when that has ended")

    def _once(self) -> str:
        with suppress(Aside), ExitStack() as unit:
            db = self.database.begin(unit)
            conn = db.connection()
            usable = self.database.says(conn)[0] == self.database.made_by
            known = kept(conn) if usable else {}  # only now: another process may have been faster
            found = look(self._files, known, self.clock, migrations(self._files))
            if not usable:
                raise Aside("no database of this program")
            if found.gone:
                refuse_gone(self._files, tuple(dump_lines.COLUMNS), had_rows=_had_rows(known, found))
            nothing_new = not found.changed and (bool(known) or says_same(conn))
            mixed_policy = ""
            sql_modes = [mode for name, mode in found.modes.items() if not name.endswith(".json")]
            if nothing_new and sql_modes:
                old_policy, = told(conn, DUMP_POLICY)
                if old_policy:
                    old_mode, _, stored = old_policy.partition(":")
                    if old_mode in ("none", "gzip", "zstd") and any(mode != old_mode for mode in sql_modes):
                        mixed_policy = f"mixed:{stored or 'True'}"
            if not nothing_new or found.stamps != known or mixed_policy:
                if not fits(conn.serialize()):
                    raise Damaged(str(self.database.path))
                if nothing_new:
                    keep_stamps(db, found.stamps)
                    if mixed_policy:
                        note(db, {DUMP_POLICY: mixed_policy})
                else:
                    ShortWay(db, self.database, self.dump_format).go(found)
                    self._end(db, found, True)
                put_sum(conn)
            with self.database.ready(unit, db):
                return "same" if nothing_new else "changed"
        return self._whole(found)

    def _whole(self, found: Found) -> str:
        """All files, by the reader of the codec: it alone says what is wrong with them."""
        try:
            files: dict[str, bytes] = {}
            modes: set[str] = set()
            for name in found.stamps:
                if name.endswith(".json"):
                    continue
                if name in found.contents:
                    data, mode = found.contents[name], found.modes.get(name, "none")
                else:
                    data, mode = self._read_with_mode(name)
                files[name] = data
                modes.add(mode)
            disk_mode = "mixed" if len(modes) > 1 else next(iter(modes), "")
            refuse_gone(self._files, tuple(dump_lines.COLUMNS), files)
            state = state_in(self._files, files, tuple(dump_lines.COLUMNS), self.dump_format)

            def last(db: Writing) -> None:
                if self.dump_format == "sqldump-6":
                    from gungye_wiki.adapters.codec import sqldump6

                    emitted = sqldump6.laid_out_files(files_of_rows(db.connection()), files.keys())
                    extras = {
                        name for name, data in files.items()
                        if data and name not in emitted and not name.startswith("deleted_row") and name != "former_name"
                    }
                    same = not extras and all(_same_file(name, _as_stored(files.get(name, b"")), data) for name, data in emitted.items())
                else:
                    same = all(
                        _as_stored(files[name]) == dump_lines.file_of(lines)
                        for table, names in by_table(files).items() if table in ORDER
                        for name, lines in files_in_database(db.connection(), table, digits_of(names[0]), self.dump_format).items()
                    )
                self._end(db, found, same, disk_mode=disk_mode)
                if state.format_errors not in ([], ["empty input"]):  # that one the rows tell
                    note(db, {FORM_ERRORS: json.dumps(state.format_errors, ensure_ascii=False)})

            transaction = self.become(state, last, True)
        except ValueError:
            if not still(self._files, found.stamps, migrations(self._files)):  # half of a change of git is no fault of the files
                raise _Changed from None
            raise
        with transaction:
            return "whole"

    def become(self, state: DumpState, last: Callable[[Writing], None], keep_refused: bool) -> ExitStack[bool | None]:
        """The open transaction in which the database holds all of this state. `last`: what is done in it before its sum is made.
        `keep_refused`: rows that break a rule are kept beside the tables, else they are RowsRefused."""
        def beside(db: Writing) -> None:
            if _keep_beside(db, state):
                note_taken_out(db)
            last(db)

        return self.database.become(state.rows, state.uids, all_times(state.rows, state.times), beside, keep_refused=keep_refused)[0]

    def begin(self) -> tuple[ExitStack[bool | None], Writing]:
        """The one transaction of a write, which sees the rows as the files say them. The caller has the lock of the files."""
        def begun() -> tuple[ExitStack[bool | None], Writing]:
            self._up()
            with ExitStack() as unit:
                db = self.database.begin(unit)
                if self.database.says(db.connection())[0] != self.database.made_by:
                    raise NotLiving("another version of this program has just filled the database")
                if not fits(db.connection().serialize()):
                    raise Damaged(str(self.database.path))
                return unit.pop_all(), db
            raise AssertionError("no block of this keeps an error")

        with unquoted(self.database.path):
            found: tuple[ExitStack[bool | None], Writing] = self.database.even_when_damaged(begun)
            return found

    def _read_with_mode(self, name: str) -> tuple[bytes, str]:
        try:
            return compression.read_dump_with_mode(self._files / path_of(name))
        except FileNotFoundError:
            raise _Changed from None

    def _end(self, db: Writing, found: Found, same: bool, *, disk_mode: str | None = None) -> None:
        """What the database says of the files. The stamps are those of what was read, or everything is taken back."""
        if not still(self._files, found.stamps, migrations(self._files)):
            raise _Changed
        self.say(db, found.stamps, "1" if same else "", disk_mode=disk_mode)

    def say(self, db: Writing, stamps: Mapping[str, Stamp], same: str, *, wrote: bool = False, disk_mode: str | None = None) -> None:
        """Which files the rows are of. `same`: the value of `SAME`, "" where the lines of the files are others than SQLite writes."""
        conn = db.connection()
        mode, stored = compression.dump_options(self._files.parent)
        local = "" if stored else _passage_digest(conn)
        note(db, {LOCAL_PASSAGES: local})
        if wrote or disk_mode == "":
            note(db, {DUMP_POLICY: f"{mode}:{stored}"})
        elif disk_mode is not None:
            note(db, {DUMP_POLICY: f"{disk_mode}:{stored}"})
        since = since_of(by_key(_lines_of_times(conn, [SINCE])))
        fingerprint = with_passages(state_of(stamps), local)
        self.database.note_state(db, compute_fingerprint(self.database.pack.raw_fingerprint, fingerprint), RowTimes(since, {}))
        if same:
            note(db, {SAME: same})
        keep_stamps(db, stamps)


def _passage_digest(conn: sqlite3.Connection) -> str:
    digest = hashlib.sha256()
    for row in numbered(conn, "chunk", in_order=True).values():
        digest.update(json.dumps(row, sort_keys=True).encode("ascii"))
    return digest.hexdigest()


class ShortWay:
    """The changed files alone. `Aside`, and the caller takes everything back."""

    def __init__(self, db: Writing, database: LivingDatabase, dump_format: str = dump_lines.WITH_TEXT) -> None:
        self._db, self._conn, self._pack, self._format = db, db.connection(), database.pack, dump_format

    def go(self, found: Found) -> None:
        try:
            self._go(found)
        except _REFUSED as exc:
            raise Aside(f"{type(exc).__name__}: {exc}") from exc

    def _go(self, found: Found) -> None:
        conn = self._conn
        is_v6 = self._format == "sqldump-6"
        if not says_same(conn):
            raise Aside("the lines of the files were not those of SQLite before")
        if found.gone:
            raise Aside("a file is gone")
        if any_refused(conn):
            raise Aside("a row that is refused may be taken now")
        if odd := [name for name in found.contents if table_of(name) not in ORDER]:
            raise Aside(f"it says what other files mean: {odd[0]}")
        known = kept(conn)
        if odd := [name for name in found.contents if name not in known and ("/" in name or table_of(name) in map(table_of, known))]:
            raise Aside(f"the table is divided otherwise than before: {odd[0]}")
        files: dict[str, list[str]] = {}
        new: dict[str, list[dump_lines.Taken]] = {}
        gone: dict[str, list[dump_lines.Taken]] = {}
        existing_v6: dict[str, dict[int, Row]] = {}
        for table, names in by_table(found.contents).items():
            was = _files_in_database_v6(conn, table, digits_of(names[0]), existing_v6) if is_v6 else files_in_database(conn, table, digits_of(names[0]), self._format)
            new[table], gone[table] = [], []
            for name in names:
                data = found.contents[name]
                if data and not data.endswith((b"\n", b"\r")):
                    raise Aside(f"{path_of(name)}: the end of the last line is missing")
                try:
                    files[name] = dump_lines.lines_in(table, data)
                    changed = dump_lines.changed(files[name], was[name])
                    if is_v6:
                        new[table] += _take_v6(table, changed.new, existing_v6.get(table, {}))
                        gone[table] += _take_v6(table, enumerate(changed.gone, 1), existing_v6.get(table, {}))
                    else:
                        new[table] += dump_lines.take(table, changed.new, dump_format=self._format)
                        gone[table] += dump_lines.take(table, enumerate(changed.gone, 1), dump_format=self._format)
                except ValueError as exc:
                    raise Aside(str(exc)) from exc
            if table in TABLE_SPECS and any(normalize_row(table, t.row) != t.row for t in new[table]):
                raise Aside(f"{path_of(table)}: a value that is written otherwise")
        self._look_at_names(new)
        self._look_at_numbers(new, gone)
        change = Change(takes_out=any(gone.values()))
        for table in (t for t in new if t in TABLE_SPECS):
            change.rows[table] = {t.uid: t.row for t in new[table] if t.uid is not None}
            change.gone[table] = {t.uid for t in gone[table] if t.uid is not None} - change.rows[table].keys()
        if is_v6:
            _refuse_gone_with_details(change.gone, existing_v6)
        if passages := change.rows.get(PASSAGES):
            held = held_texts(conn, list(passages.values()))
            change.rows[PASSAGES] = {uid: with_text(row, held) for uid, row in passages.items()}
        if len(change):
            apply(self._db, self._pack, change)
        if is_v6:
            _check_v6_detail_order(conn, by_table(files), existing_v6)
        self._put_notes(new.get("note", []), gone.get("note", []))
        self._put_times(new, gone)
        for table, names in by_table(files).items():
            stands = _files_in_database_v6(conn, table, digits_of(names[0])) if is_v6 else files_in_database(conn, table, digits_of(names[0]), self._format)
            if odd := [name for name in names if files[name] != stands[name]]:
                raise Aside(f"the lines of {odd[0]} are in another order, one stands there twice, or one belongs in another part")
        end_rows(self._db, change.takes_out)

    def _look_at_names(self, new: Mapping[str, list[dump_lines.Taken]]) -> None:
        """A deletion hides its row and all that hangs on it, whatever file that stands in. Who changes `deleted_row` goes the whole way."""
        keys = deletions_in(self._conn).keys()
        if keys and take_out(Rows({table: [t.row for t in taken] for table, taken in new.items() if table in TABLE_SPECS}), keys)[1]:
            raise Aside("a row that is, or hangs on, the key of a deleted one")

    def _look_at_numbers(self, new: Mapping[str, list[dump_lines.Taken]], gone: Mapping[str, list[dump_lines.Taken]]) -> None:
        """Every row has a number of its own, whatever its table is."""
        come = {table: [t.uid for t in taken] for table, taken in new.items() if table in TABLE_SPECS}
        if any(count > 1 for count in Counter(uid for uids in come.values() for uid in uids).values()):
            raise Aside("a number twice")
        for table, uids in come.items():
            own = {t.uid for t in gone[table]}
            there = [uid for uid in uids if uid is not None]
            other = [uid for uid in there if uid not in own]
            if numbers_there(self._conn, other) or numbers_there(self._conn, there, table):
                raise Aside("a number that another row has")

    def _put_notes(self, new: Iterable[dump_lines.Taken], gone: Iterable[dump_lines.Taken]) -> None:
        new = list(new)
        if any(t.uid != note_number(t.row) for t in new):
            raise Aside("a note under a number that is not its own")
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
        settle_times(self._db, keys)


def settle_times(db: Writing, keys: Iterable[str]) -> None:
    """`row_time` of the rows with these keys, from their lines, their content and their evidence as they stand now."""
    keys = set(keys)
    rows, numbers = _rows_with_evidence(db.connection(), keys)
    dates = all_times(rows, by_key(_lines_of_times(db.connection(), keys))).rows
    take(db, MODELS["row_time"], numbers.values())
    add(db, MODELS["row_time"], ((numbers[key], line[0], line[1], int(line[2])) for key, line in dates.items() if line))


def _had_rows(known: Mapping[str, Stamp], found: Found) -> set[str]:
    """The tables of the files that are gone and had rows. Where no other file with rows is as it was, another wiki stands there now: none."""
    same = any(stamp.blob == found.stamps[name].blob for name, stamp in known.items() if name in found.stamps and stamp.blob != EMPTY)
    return {table_of(name) for name in found.gone if known[name].blob != EMPTY} if same else set()


def numbers_there(conn: sqlite3.Connection, uids: Iterable[int], but: str = "") -> bool:
    """Whether a row has one of these numbers, in any table `but` this one."""
    wanted = sorted(set(uids))
    if not wanted:
        return False
    stored: list[Any] = [MODELS[t] for t in TABLE_ORDER if t != but]
    return any(ask_chunked(conn, wanted, lambda chunk: m.select(m.uid).where(m.uid.in_(chunk)).limit(1)) for m in stored)


def _as_stored(data: bytes) -> bytes:
    """With the line ends that a file of ours has."""
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def _same_file(name: str, stored: bytes, written: bytes) -> bool:
    """`sqldump-6`: git joins the lines of two sides of some tables in any order, and that says the same."""
    from gungye_wiki.adapters.codec import sqldump6

    if sqldump6.is_union_table(table_of(name)):
        return sorted(stored.split(b"\n")) == sorted(written.split(b"\n"))
    return stored == written


def deletions_in(conn: sqlite3.Connection) -> Deletions:
    """What is deleted, by the names it has now, without the text of any row."""
    held = GONE._meta.sorted_field_names
    lines = [dict(zip(held, r)) for r in ask(conn, GONE.select())]
    return Deletions({**dict.fromkeys(SIDE_SPECS["deleted_row"][0]), **line, UID: tsid.to_text(line[UID])} for line in lines)


def _keep_beside(db: Writing, state: DumpState) -> bool:
    """What the files say besides the rows. Whether something went out for it."""
    return any([
        settle(db, MODELS["note"], ((note_number(n), *(n[c] for c in SIDE_SPECS["note"][0])) for n in note_lines(state.notes)), UID),
        settle(db, TIME_LINE, lines_of_times(state.times), "row_key"),
        keep_gone(db, state.deletions),
    ])


def keep_gone(db: Writing, deletions: Deletions) -> bool:
    gone = ({**e.line, "row_key": key, UID: tsid.from_text(e.line[UID])} for key, entries in deletions.entries.items() for e in entries)
    return settle(db, GONE, (tuple(line[c] for c in GONE._meta.sorted_field_names) for line in gone), "row_key")


def lines_of_times(times: Mapping[str, Iterable[Row]]) -> Iterator[tuple[Any, ...]]:
    return (tuple(line[c] for c in TIME_LINE._meta.sorted_field_names) for lines in times.values() for line in lines)


def settle(db: Writing, model: type[pw.Model], lines: Iterable[tuple[Any, ...]], by: str, only: Iterable[Any] | None = None) -> bool:
    """The table holds these lines then, those with one value of `by` in their order. Only what differs is written. Whether lines went out.
    `only`: the values of `by` that this is about; lines with others stay."""
    names = model._meta.sorted_field_names
    at = names.index(by)

    def grouped(found: Iterable[tuple[Any, ...]]) -> dict[Any, list[tuple[Any, ...]]]:
        held: dict[Any, list[tuple[Any, ...]]] = {}
        for line in found:
            held.setdefault(line[at], []).append(line)
        return held

    if only is None:
        raw = ask(db.connection(), model.select().order_by(pw.SQL("rowid"))).fetchall()
    else:
        with_rid = ask_chunked(
            db.connection(),
            sorted(set(only)),
            lambda chunk: model.select(pw.SQL("rowid"), *(getattr(model, c) for c in names)).where(getattr(model, by).in_(chunk)),
        )
        with_rid.sort(key=lambda line: int(line[0]))
        raw = [tuple(line[1:]) for line in with_rid]
    was = grouped(raw)
    now = grouped(lines)
    other = {key for key in was.keys() | now.keys() if was.get(key) != now.get(key)}
    take(db, model, other & was.keys(), by)
    add(db, model, (line for key in sorted(other & now.keys()) for line in now[key]))
    return not other.isdisjoint(was)


def times_in_order(conn: sqlite3.Connection) -> list[Row]:
    """Every line of `row_time` as its file holds them: by key, and the lines of one key in the order they came."""
    columns = SIDE_SPECS["row_time"][0]
    line: Any = TIME_LINE
    found = ask(conn, line.select(*(getattr(line, c) for c in columns)).order_by(*(pw.SQL(c) if c == "rowid" else getattr(line, c) for c in ORDER["row_time"])))
    return [dict(zip(columns, values)) for values in found]


def _lines_of_times(conn: sqlite3.Connection, keys: Iterable[str]) -> list[Row]:
    columns = SIDE_SPECS["row_time"][0]
    return [dict(zip(columns, r)) for r in ask_in_cached(conn, "time_line", tuple(columns), "row_key", sorted(set(keys)))]


def _rows_with_evidence(conn: sqlite3.Connection, keys: Iterable[str]) -> tuple[Rows, dict[str, int]]:
    """The rows of these keys that have times, with their evidence, and the numbers of the rows by key."""
    rows, sorted_keys = Rows.empty(), sorted(set(keys))
    named = ask_in_cached(conn, "item", ("row_key", "uid"), "row_key", sorted_keys)
    numbers = {key: uid for key, uid in named if parse_row_key(key)[0] in TIMED_TABLES}
    for table in (*TIMED_TABLES, "evidence"):
        view = VIEW[table]
        merged: dict[int, dict[str, Any]] = {}
        if table == "evidence":
            for chunk in chunks_of(sorted_keys):
                merged |= numbered(conn, table, view.row_key.in_(chunk))
        else:
            uids = sorted(uid for key, uid in numbers.items() if parse_row_key(key)[0] == table)
            for chunk in chunks_of(uids):
                merged |= numbered(conn, table, view.uid.in_(chunk))
        rows.set_table(table, [without_empty(table, row) for row in merged.values()])
    return rows, numbers


def files_of_rows(conn: sqlite3.Connection) -> dict[str, bytes]:
    """`sqldump-6`: name -> the content that SQLite writes for each file but those of deletions, whose text it does not keep."""
    from gungye_wiki.adapters.codec import sqldump6
    from gungye_wiki.adapters.store.living import rows_in
    from gungye_wiki.adapters.store.read_models import NOTE
    from gungye_wiki.domain.stale_note import noticed

    full_rows, full_uids = rows_in(conn)
    note_cols = SIDE_SPECS["note"][0]
    full_notes = [
        {**n, UID: tsid.to_text(note_number(n))}
        for n in note_lines(noticed(dict(zip(note_cols, line)) for line in ask(conn, NOTE.select())))
    ]
    return sqldump6.encode_from_state(full_rows, full_uids, times=times_in_order(conn), notes=full_notes, deleted_lines=None)


_MANDATORY_DETAILS = frozenset({"evidence", "chunk"})


def _v6_carry_details(table: str, uid: int, raw: Row, existing: Mapping[int, Row]) -> None:
    """Validates `detail_sha` for a `sqldump-6` core line and carries over existing detail JSON fields."""
    from gungye_wiki.adapters.codec import sqldump6

    sha = raw.pop(sqldump6.DETAIL_SHA)
    if uid in existing:
        old = existing[uid]
        old_sha = sqldump6.detail_digest(table, old)
        if sha != old_sha:
            raise ValueError("detail_sha changed without detail file")
        if old_sha is not None:
            if table == "node" and old["type"] != raw["type"]:
                raise ValueError("node type changed with details")
            if table == "edge" and old["rel"] != raw["rel"]:
                raise ValueError("edge rel changed with details")
        if table == "source":
            raw["settings_json"] = old.get("settings_json", "{}")
        elif table in ("node", "edge"):
            raw["attrs_json"] = old.get("attrs_json", "{}")
        elif table in ("evidence", "chunk"):
            raw["locator_json"] = old.get("locator_json", "{}")
            raw["anchor_json"] = old.get("anchor_json", "{}")
            if table == "chunk":
                raw["text"] = None
    else:
        if table in _MANDATORY_DETAILS:
            raise ValueError(f"new {table} row requires locator and anchor files")
        if sha is not None:
            raise ValueError("new row has detail_sha")
        if table == "source":
            raw["settings_json"] = "{}"
        elif table in ("node", "edge"):
            raw["attrs_json"] = "{}"


def _check_v6_detail_order(
    conn: sqlite3.Connection,
    tables: Iterable[str],
    existing_v6: Mapping[str, Mapping[int, Row]],
) -> None:
    """Falls back to `_whole` if an in-place PK rename changed the canonical order of detail-bearing rows."""
    from gungye_wiki.adapters.codec import sqldump6

    for table in tables:
        if table not in sqldump6.DETAIL_SHA_TABLES:
            continue
        must = table in _MANDATORY_DETAILS
        was_uids = [
            uid for _, uid in sorted(
                ((row, uid) for uid, row in existing_v6.get(table, {}).items() if must or sqldump6.detail_digest(table, row) is not None),
                key=lambda x: row_pk_tuple(table, x[0]),
            )
        ]
        if not was_uids:
            continue
        now_rows = numbered(conn, table, in_order=True)
        now_uids = [
            uid for _, uid in sorted(
                ((row, uid) for uid, row in now_rows.items() if must or sqldump6.detail_digest(table, row) is not None),
                key=lambda x: row_pk_tuple(table, x[0]),
            )
        ]
        if was_uids != now_uids:
            raise Aside(f"detail order changed for {table}")


def _refuse_gone_with_details(gone: Mapping[str, set[int]], existing_v6: Mapping[str, Mapping[int, Row]]) -> None:
    from gungye_wiki.adapters.codec import sqldump6

    for table, uids in gone.items():
        if table not in sqldump6.DETAIL_SHA_TABLES:
            continue
        if table in _MANDATORY_DETAILS and uids:
            raise Aside(f"removed {table} row has locator and anchor files")
        rows = existing_v6.get(table, {})
        if any(uid in rows and sqldump6.detail_digest(table, rows[uid]) is not None for uid in uids):
            raise Aside("removed row still has details")


def _take_v6(table: str, lines: Iterable[tuple[int, str]], existing: Mapping[int, Row]) -> list[dump_lines.Taken]:
    """Parses changed `sqldump-6` core lines for `ShortWay`, refusing anything that needs detail files or `_whole`."""
    from gungye_wiki.adapters.codec import sqldump6

    cols = sqldump6.core_columns(table)
    taken: list[dump_lines.Taken] = []
    for number, line in lines:
        raw = sqldump6.parse_insert(line, table)
        if tuple(raw.keys()) != cols or sqldump6.format_insert(table, cols, raw) != line:
            raise ValueError("non-canonical sqldump-6 line")
        if needs_newer(table, raw):
            raise ValueError("needs newer version")
        if table == "row_time":
            if problem := side_problem(table, raw):
                raise ValueError(problem)
            taken.append(dump_lines.Taken(number, raw, None))
            continue
        uid = tsid.from_text(str(raw.pop(UID)))
        if table == "note":
            if problem := note_problem(raw):
                raise ValueError(problem)
            taken.append(dump_lines.Taken(number, raw, uid))
            continue
        if None in row_pk_tuple(table, raw):
            raise ValueError("missing primary key")
        if table in sqldump6.DETAIL_SHA_TABLES:
            _v6_carry_details(table, uid, raw, existing)
        taken.append(dump_lines.Taken(number, raw, uid))
    return taken


def _files_in_database_v6(
    conn: sqlite3.Connection,
    table: str,
    digits: int,
    hydrated_out: dict[str, dict[int, Row]] | None = None,
) -> dict[str, list[str]]:
    """`sqldump-6`: name -> the canonical lines SQLite writes for each part of `table`."""
    from gungye_wiki.adapters.codec import sqldump6
    from gungye_wiki.adapters.store.read_models import NOTE
    from gungye_wiki.domain.stale_note import noticed

    cols = sqldump6.core_columns(table)
    if table in TABLE_ORDER:
        hydrated = numbered(conn, table, in_order=True)
        if hydrated_out is not None:
            hydrated_out[table] = hydrated
        paired: list[tuple[Row, int]] = [(row, uid) for uid, row in hydrated.items()]
        if table in TABLE_SPECS and (refused := refused_in(conn, [table])):
            paired.extend((r.row, r.uid) for r in refused)
        paired.sort(key=lambda x: row_pk_tuple(table, x[0]))
        has_sha = table in sqldump6.DETAIL_SHA_TABLES
        lines = [
            sqldump6.format_insert(
                table, cols,
                {**row, sqldump6.DETAIL_SHA: sqldump6.detail_digest(table, row), UID: tsid.to_text(uid)}
                if has_sha else {**row, UID: tsid.to_text(uid)},
            )
            for row, uid in paired
        ]
        return divided(table, list(zip((r for r, _ in paired), lines, strict=True)), digits)
    if table == "note":
        note_cols = SIDE_SPECS["note"][0]
        rows = [{**n, UID: tsid.to_text(note_number(n))} for n in note_lines(noticed(dict(zip(note_cols, line)) for line in ask(conn, NOTE.select())))]
    else:
        rows = times_in_order(conn)
    lines = [sqldump6.format_insert(table, cols, row) for row in rows]
    return divided(table, list(zip(rows, lines, strict=True)), digits)


def files_in_database(conn: sqlite3.Connection, table: str, digits: int, dump_format: str = dump_lines.WITH_TEXT) -> dict[str, list[str]]:
    """Name -> the lines of that file, for all files of a table that is divided so."""
    if dump_format == "sqldump-6":
        return _files_in_database_v6(conn, table, digits)
    return divided(table, rows_with_lines(conn, table, dump_format), digits)


def rows_with_lines(conn: sqlite3.Connection, table: str, dump_format: str) -> list[tuple[Row, str]]:
    """In the order of the table, each with the line that SQLite writes for it. A row that is refused stands at its place among them."""
    more = OPTIONAL_COLUMNS.get(table, ())
    columns = (*more, *dump_lines.columns_of(table, dump_format))
    if table in ("source", "node", "edge", "evidence", "chunk"):
        hydrated = numbered(conn, table, in_order=True)
        rows = [{**{c: row.get(c) for c in columns if c != UID}, UID: tsid.to_text(uid)} for uid, row in hydrated.items()]
        rows = [{c: v for c, v in row.items() if v is not None or c not in more} for row in rows]
        rows.sort(key=lambda row: row_pk_tuple(table, row))
    else:
        kept_in = READ_FROM[table]
        order = [pw.SQL(c) if c == "rowid" else getattr(kept_in, c) for c in ORDER[table]]
        found = ask(conn, kept_in.select(*(getattr(kept_in, c) for c in columns)).order_by(*order))
        rows = [{c: v for c, v in zip(columns, r) if v is not None or c not in more} for r in found]
        if columns[-1] == UID:
            rows = [{**row, UID: tsid.to_text(int(str(row[UID])))} for row in rows]
    lines = list(zip(rows, dump_lines.lines_of(table, rows, dump_format), strict=True))
    if table not in TABLE_SPECS or not (refused := refused_in(conn, [table])):
        return lines
    beside = _encoded(table, columns[len(more):], [{**r.row, UID: tsid.to_text(r.uid)} for r in refused])
    return sorted([*lines, *zip((r.row for r in refused), beside, strict=True)], key=lambda x: (row_pk_tuple(table, x[0]), x[1]))
