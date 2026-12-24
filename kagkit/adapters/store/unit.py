"""The port `rows` served from the living database: SQLite finds the rows, and no SQL file is opened that is as it was.

The text of deleted rows stands in the files alone, so `deletions` reads them, when there is a deletion.

A change puts its rows into SQLite, which refuses what breaks a rule, then the changed files into place, and then it commits. Where
the living database cannot serve, because the files break a rule or there is no place for it, a change goes over the files: so a
wiki that a merge has broken can be repaired. No command uses this module yet.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Iterable, Iterator, Mapping
from contextlib import ExitStack, contextmanager, suppress
from functools import cached_property
from pathlib import Path
from typing import Any

import peewee as pw

from kagkit.adapters.codec.deletions import TABLE as DELETED, moved_in
from kagkit.adapters.codec.journal import _replace
from kagkit.adapters.codec.sqldump import Beside, refuse_newer, side_files, state_in
from kagkit.adapters.codec.units import Asked, Ending, FileChange, changing, checked, looking
from kagkit.adapters.codec.with_git import refuse_while_git_writes
from kagkit.adapters.store.dump_lines import COLUMNS, file_of
from kagkit.adapters.store.file_tables import TIME_LINE
from kagkit.adapters.store.import_files import (
    FileImport, deletions_in, keep_gone, lines_in_database, lines_of_times, numbers_there, says_same, settle, settle_times,
)
from kagkit.adapters.store.living import FORM_ERRORS, SAME, WRITTEN, NotLiving, end_rows, put_sum, rows_in
from kagkit.adapters.store.models import MODELS
from kagkit.adapters.store.opened import among, ask
from kagkit.adapters.store.read_models import BUILD_INFO, VIEW, cols
from kagkit.adapters.store.rows import Writing
from kagkit.adapters.store.stamps import Stamp, blob_of, kept, migrations, placed, staged, state_of, unchanged, untouched
from kagkit.adapters.store.stored_text import unquoted
from kagkit.adapters.store.sync import apply, difference
from kagkit.domain import former_names
from kagkit.domain.disclosure import KIND_COLUMNS
from kagkit.domain.faults import RowsRefused
from kagkit.domain.model import SIDE_SPECS, TABLE_ORDER, TABLE_SPECS, DumpState, Rows, row_pk_tuple
from kagkit.domain.redaction import Refusal
from kagkit.domain.removal import Deletions
from kagkit.domain.row_hash import parse_row_key, row_key_for_row
from kagkit.domain.row_time import SINCE, TIMED_TABLES, by_key
from kagkit.domain.row_uids import NUMBERED, key_of
from kagkit.domain.stale_note import noticed
from kagkit.domain.stored_tables import walk
from kagkit.ports.protocols import Clock
from kagkit.ports.rows import Change, Key, Row, Why

_TIME_LINE: Any = TIME_LINE  # the stubs of Peewee know no column of these
_NOTE: Any = MODELS["note"]
_CHUNK: Any = MODELS["chunk"]
Where = Mapping[str, Collection[Any]]  # column -> the values that a row may have there
_ALL: Where = {}


class LivingUnit(Asked):
    """`conn`: a transaction that sees one state of the rows, also those of links to other wikis."""

    def __init__(self, conn: sqlite3.Connection, files: Path, clock: Clock, only: tuple[str, ...] = ()) -> None:
        super().__init__(only)
        self._opened, self._files, self._clock = conn, files, clock
        self._numbers: dict[tuple[str, Key], int] = {}  # of the rows that were asked for

    @property
    def _conn(self) -> sqlite3.Connection:
        return self._opened

    def _stored(self, table: str, where: Where = _ALL) -> list[Row]:
        """Copies, in the order of the key."""
        view, (names, key) = VIEW[table], TABLE_SPECS[table]
        query = view.select(view.uid, *cols(table)).order_by(*(getattr(view, c) for c in key))
        if where:
            query = query.where(*(_asked(view, c, values) for c, values in where.items()))
        found = []
        for uid, *line in ask(self._conn, query):
            found.append(row := dict(zip(names, line)))
            self._numbers[key_of(table, row)] = uid
        return found

    def _rows(self, table: str, where: Where = _ALL) -> list[Row]:
        """What a caller sees."""
        return self._stored(table, where)

    def get(self, table: str, key: Key) -> Row | None:
        self._is_key(table, key)
        found = self._rows(table, {c: {value} for c, value in zip(TABLE_SPECS[table][1], key)})
        return found[0] if found else None

    def find(self, table: str, **where: Any) -> list[Row]:
        return self._rows(table, self._wanted(table, where))

    def about(self, keys: Collection[tuple[str, Key]]) -> Rows:
        self._whole()
        return _about(self._rows, keys)

    @cached_property
    def _all(self) -> tuple[Rows, dict[Any, int]]:
        return rows_in(self._conn)

    def everything(self) -> Rows:
        self._whole()
        return self._all[0]

    def uids(self) -> dict[tuple[str, Key], int]:
        self._whole()
        return dict(self._all[1])

    def mark(self) -> str:
        return state_of(kept(self._conn))

    def times(self, keys: Collection[str] | None = None) -> dict[str, list[Row]]:
        self._whole()
        columns, line = SIDE_SPECS["row_time"][0], _TIME_LINE
        query = line.select(*(getattr(line, c) for c in columns)).order_by(pw.SQL("rowid"))
        return by_key(dict(zip(columns, x)) for x in ask(self._conn, query if keys is None else query.where(_one_of(line.row_key, set(keys)))))

    def format_errors(self) -> list[str]:
        self._whole()
        if (told := self._told(FORM_ERRORS)) is not None:
            return list(json.loads(told))
        there = any(ask(self._conn, VIEW[table].select(pw.SQL("1")).limit(1)).fetchone() for table in TABLE_ORDER)
        return [] if there or not says_same(self._conn) else ["empty input"]  # not the same: all rows there are are hidden

    def _told(self, name: str) -> str | None:
        """What the database says of itself."""
        found = ask(self._conn, BUILD_INFO.select(BUILD_INFO.value).where(BUILD_INFO.key == name)).fetchone()
        return None if found is None else str(found[0])

    def deletions(self) -> Deletions:
        """The stored ones, with what a merge has brought beside them."""
        return moved_in(self._in_files(), self._clock)

    def _in_files(self) -> DumpState:
        """The deletions with their text, and what a merge has brought beside them: that stands in any file, and without a merge
        `deleted_row` says all."""
        known = kept(self._conn)
        names = [name for name in known if name in COLUMNS and (name == DELETED or not says_same(self._conn))]
        paths = {name: self._files / f"{name}.sql" for name in names}
        state = None
        with suppress(FileNotFoundError):
            files = {name: path.read_bytes() for name, path in paths.items()}
            if all(blob_of(data) == known[name].blob for name, data in files.items()):
                state = state_in(self._files, files, tuple(COLUMNS))
        moved = {path.name: path for path in migrations(self._files)}
        if state is None or moved.keys() != _moves_in(known) or not all(unchanged(path, known[name]) for name, path in moved.items()):
            raise ValueError(f"the files in {self._files} were changed while this was read; run this again")
        return state


def _moves_in(known: Mapping[str, Stamp]) -> set[str]:
    return {name for name in known if name.endswith(".json")}


def _about(rows: Any, keys: Collection[tuple[str, Key]]) -> Rows:
    """`rows(table, where)` gives what `with_parents` asks for."""
    def with_keys(table: str, wanted: Collection[Key]) -> Iterable[Row]:
        first = TABLE_SPECS[table][1][0]  # an index begins with it
        return (row for row in rows(table, {first: {k[0] for k in wanted}}) if row_pk_tuple(table, row) in wanted)

    return walk(keys, with_keys, lambda table, named: rows(table, {"row_key": named}))


def _one_of(column: Any, values: Collection[Any]) -> Any:
    given = sorted(value for value in values if value is not None)
    found = column == given[0] if len(given) == 1 else column.in_(among(given))
    return found if None not in values else found | column.is_null() if given else column.is_null()


def _asked(view: Any, name: str, values: Collection[Any]) -> Any:
    """The view gives the name of a parent, and no index knows that there is none: the stored row has its number, or nothing."""
    if name != "parent_id":
        return _one_of(getattr(view, name), values)
    parent = _CHUNK.alias()
    found = _CHUNK.parent.in_(parent.select(parent.uid).where(_one_of(parent.chunk_id, {value for value in values if value is not None})))
    return view.uid.in_(_CHUNK.select(_CHUNK.uid).where(found | _CHUNK.parent.is_null() if None in values else found))


class LivingChange(Ending, LivingUnit):
    """`begun`: the one transaction of this change, from its first reading to `keep`. The caller has the lock of the files."""

    def __init__(self, way: FileImport, codec: Any, files: Path, clock: Clock, begun: tuple[ExitStack[bool | None], Writing]) -> None:
        self._unit = begun[0]
        self._db = begun[1]
        super().__init__(self._db.connection(), files, clock)
        self._way, self._codec = way, codec
        self._new: dict[str, dict[Key, Row | None]] = {table: {} for table in TABLE_ORDER}  # None: taken out

    @property
    def _conn(self) -> sqlite3.Connection:
        self._going_on()
        return self._opened

    def end(self) -> None:
        super().end()
        self._take_back()

    def _take_back(self) -> None:
        """Nothing, where the transaction has ended already."""
        unit, self._unit = self._unit, ExitStack()
        unit.__exit__(RuntimeError, RuntimeError("not kept"), None)

    # Reading: the stored rows with what was put and taken

    def _with_new(self, table: str, rows: list[Row], where: Where = _ALL) -> list[Row]:
        if not (new := self._new[table]):
            return rows
        came = [dict(row) for row in new.values() if row is not None and all(row[c] in values for c, values in where.items())]
        return sorted([*(row for row in rows if row_pk_tuple(table, row) not in new), *came], key=lambda row: row_pk_tuple(table, row))

    def _rows(self, table: str, where: Where = _ALL) -> list[Row]:
        return self._with_new(table, self._stored(table, where), where)

    def _changed(self, rows: Rows) -> Rows:
        return Rows.in_order({table: self._with_new(table, rows.table(table)) for table in TABLE_ORDER})

    def everything(self) -> Rows:
        return self._changed(super().everything())

    # Collecting

    def put(self, table: str, rows: Iterable[Row]) -> None:
        self._going_on()
        self._named(table)
        self._new[table].update({row_pk_tuple(table, row): row for row in [checked(table, row) for row in rows]})

    def take(self, table: str, keys: Iterable[Key]) -> None:
        self._going_on()
        self._named(table)
        self._new[table].update(dict.fromkeys(keys))

    def become(self, rows: Rows) -> None:
        self._going_on()
        stored = super().everything()
        for table in TABLE_ORDER:
            had, now = stored.by_key(table), rows.by_key(table)
            self._new[table] = {**{key: dict(row) for key, row in now.items() if had.get(key) != row}, **dict.fromkeys(had.keys() - now.keys())}

    # Keeping

    def keep(self, why: Why = Why()) -> tuple[Refusal, ...]:
        self._going_on()
        try:
            return self._keep(why)
        finally:
            self.end()

    def _keep(self, why: Why) -> tuple[Refusal, ...]:
        self._known, self._tidy = kept(self._conn), self._told(SAME) == WRITTEN
        around, new = self._around()
        self._codec.look_at_new(around.rows, new)
        if {path.name for path in migrations(self._files)} != _moves_in(self._known):
            return self._over_the_files(why)  # who moves ids writes that file before this, and the deletions follow it
        alone = self._is_enough(around, why)
        while True:
            state, rows = (around, new) if alone else (self._state(super().everything(), super().uids(), self.times()), self.everything())
            state = self._with_deletions(state, why)
            deletions = state.deletions if why.deletions is None and self._tidy else why.deletions
            rows, refused, deletions = self._codec.ruled(state, rows, why.by_hand, why.moved, deletions)
            if refused and alone:
                alone = False  # what is left out may take others along
                continue
            if refused and why.whole:
                return refused
            beside = self._codec.beside(state, rows, deletions, why.moved, why.restored, why.seen)
            if not alone or not numbers_there(self._conn, set(beside.uids.values()) - set(state.uids.values())):
                break
            alone = False
        for table in KIND_COLUMNS:
            for row in rows.table(table):
                refuse_newer(table, row)
        try:
            with unquoted(self._way.database.path):
                files = self._into_sqlite(state, rows, beside, alone)
        except (sqlite3.Error, NotLiving, OverflowError, ValueError):
            return self._over_the_files(why)
        if files:
            self._write(files)
        return tuple(refused)

    def _over_the_files(self, why: Why) -> tuple[Refusal, ...]:
        """The same change without this transaction. That way says what is wrong with each row, and it takes a fault that was there."""
        self.end()
        folder = str(self._files)
        return tuple(self._codec.write(
            folder, self._changed(self._codec.read(folder)), by_hand=why.by_hand, moved=why.moved, restored=why.restored,
            deletions=why.deletions, seen=why.seen, whole=why.whole))

    # What the rules look at

    def _is_enough(self, around: DumpState, why: Why) -> bool:
        """Whether the rules need no more than the changed rows and what is around them. They do where names move or a row comes back, for
        notes on a text that any evidence may cite, until a line says that all rows have times, and after a change that no write of ours made."""
        others = why.moved or why.restored or why.deletions is not None or why.seen.differs or around.notes or self._codec.attaches
        return not others and SINCE in around.times and self._tidy

    def _around(self) -> tuple[DumpState, Rows]:
        """The changed rows with their owners, evidence, reviews, former names and all that they refer to: as they are stored, and as they
        are to be. Every other row is in both or in none, for one of them alone would count as new or gone."""
        keys = {(table, key) for table, new in self._new.items() for key in new}
        for table in NUMBERED:
            for key in self._new[table]:
                with suppress(ValueError):  # no key of any row: the rules say so
                    keys.add(parse_row_key(str(key[0])))
        keys |= {key_of("source", row) for row in self._rows("source")}  # they say which other wikis may be named
        if nodes := {key[0] for key in self._new["node"]}:
            keys |= {key_of(former_names.TABLE, row) for row in self._stored(former_names.TABLE, {"node": nodes})}
        stored, seen = _about(self._stored, keys), _about(self._rows, keys)
        before, after = {}, {}
        for table, new in self._new.items():
            had = stored.by_key(table)
            others = [row for key, row in {**had, **seen.by_key(table)}.items() if key not in new]
            before[table] = _sorted(table, [*others, *(had[key] for key in new if key in had)])
            after[table] = _sorted(table, [*others, *(row for row in new.values() if row is not None)])
        was, now = Rows.in_order(before), Rows.in_order(after)
        names = {row_key_for_row(table, row) for rows in (was, now) for table in TIMED_TABLES for row in rows.table(table)}
        uids = {key: self._numbers[key] for table in TABLE_ORDER for key in (key_of(table, row) for row in was.table(table))}
        return self._state(was, uids, self.times({*names, SINCE})), now

    def _state(self, rows: Rows, uids: dict[tuple[str, Key], int], times: dict[str, list[Row]]) -> DumpState:
        columns = SIDE_SPECS["note"][0]
        notes = noticed(dict(zip(columns, line)) for line in ask(self._conn, _NOTE.select(*(getattr(_NOTE, c) for c in columns))))
        return DumpState(rows, "", [], times, notes, uids=uids)

    def _with_deletions(self, state: DumpState, why: Why) -> DumpState:
        """A row that comes back gets the number it had, no other gets one that a deleted row has, and one that goes may be told of in a
        line: only then their text is read."""
        moves = any((row is None) == ((table, key) in state.uids) for table, new in self._new.items() for key, row in new.items())
        read = moves or why.moved or why.restored or why.deletions is not None or not self._tidy
        held = self._in_files() if read else DumpState(state.rows, "", [], deletions=deletions_in(self._conn))
        return DumpState(state.rows, "", [], state.times, state.notes, held.deletions, held.beside, state.uids)

    # SQLite, then the files

    def _into_sqlite(self, state: DumpState, rows: Rows, beside: Beside, alone: bool) -> dict[str, bytes]:
        """Puts the rows into the open transaction and gives the files that say something else then, by their names."""
        same = says_same(self._conn)
        gone = state.deletions if beside.gone is None else Deletions(beside.gone, state.deletions.moves)
        after = DumpState(rows, "", [], by_key(beside.times.values()), beside.notes, gone, uids=beside.uids)
        if alone:
            self._put_alone(state, after)
        else:
            self._take_back()
            self._unit = self._way.become(after, self._begun)
        tables = {t for t in TABLE_ORDER if state.rows.table(t) != rows.table(t)} | {key[0] for key, _ in state.uids.items() ^ beside.uids.items()}
        files: dict[str, bytes] = {}
        for table in (t for t in TABLE_ORDER if not same or t in tables or t not in self._known):
            files |= self._if_other(table)
        files |= side_files(beside, state)
        return files | self._if_other("row_time") if files else {}

    def _begun(self, db: Writing) -> None:
        self._db = db

    def _put_alone(self, state: DumpState, after: DumpState) -> None:
        db = self._db
        change = difference(lambda table: {state.uids[key_of(table, row)]: row for row in state.rows.table(table)}, after.rows, after.uids)
        if len(change):
            apply(db, self._way.database.pack, change)
        keys = state.times.keys() | after.times.keys()
        settle(db, TIME_LINE, lines_of_times(after.times), "row_key", keys)
        settle_times(db, keys)
        end_rows(db, keep_gone(db, after.deletions) or change.takes_out)
        self._unit = self._way.database.ready(self._unit, db)

    def _if_other(self, table: str) -> dict[str, bytes]:
        """The file of this table as SQLite writes it, unless it stands there already. No file of former names until there is one."""
        data, known = file_of(lines_in_database(self._db.connection(), table)), self._known.get(table)
        other = known.blob != blob_of(data) if known else bool(data) or table != former_names.TABLE
        return {f"{table}.sql": data} if other else {}

    def _write(self, files: dict[str, bytes]) -> None:
        """From the mark in the journal on the write holds. What fails after it is no error of the write: the next command reads the files."""
        db, way, folder, known = self._db, self._way, self._files, self._known
        stamps: dict[str, Stamp] = {}

        def look_again(journal: Path) -> None:
            stamps.update(staged(journal, {name.removesuffix(".sql"): blob_of(data) for name, data in files.items()}, way.clock))
            refuse_while_git_writes(folder)
            if not untouched(folder, known, migrations(folder)):
                raise ValueError(f"the files in {folder} changed while this was written; nothing was written, run this again")

        others: list[str] = []
        written = False
        unit, self._unit = self._unit, ExitStack()
        try:
            with unit:
                folder.mkdir(parents=True, exist_ok=True)
                _replace(folder, self._codec.tables, files, look_again, {f"{name}.sql": stamp.blob for name, stamp in known.items()})
                written = True
                now, others = placed(folder, stamps)
                way.say(db, {**known, **now}, WRITTEN)
                put_sum(db.connection())
        except sqlite3.Error:
            if not written:
                raise
        if others:
            raise ValueError(f"{', '.join(f'{name}.sql' for name in others)} in {folder}: another program replaced this file just after it was "
                             "written, so its new rows may be missing there; look at the file, then make the change again")


def _sorted(table: str, rows: list[Row]) -> list[Row]:
    return sorted(rows, key=lambda row: row_pk_tuple(table, row))


@contextmanager
def look(way: FileImport, files: Path, clock: Clock, tables: tuple[str, ...]) -> Iterator[LivingUnit]:
    with looking(str(files)), way.up_to_date() as conn:
        yield LivingUnit(conn, files, clock, tables)


@contextmanager
def change(way: FileImport, codec: Any, files: Path, clock: Clock) -> Iterator[Change]:
    """`codec`: the one over the files. It has the lock and the rules of a write, and it takes the change where the database cannot."""
    with changing(codec, str(files)):
        unit: LivingChange | FileChange
        try:
            unit = LivingChange(way, codec, files, clock, way.begin())
        except (RowsRefused, NotLiving, sqlite3.Error):
            unit = FileChange(codec, str(files))
        try:
            yield unit
        finally:
            unit.end()
