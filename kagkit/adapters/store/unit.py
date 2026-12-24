"""Rows changed through the living database.

A change puts its rows into SQLite, which refuses what breaks a rule, then the changed files into place, and then it commits. Where
the living database cannot serve, because the files break a rule or there is no place for it, a change goes over the files: so a
wiki that a merge has broken can be repaired.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path
from typing import Any


from kagkit.adapters.codec.journal import _replace
from kagkit.adapters.codec.sqldump import Beside, refuse_newer, side_files
from kagkit.adapters.codec.units import Ending, FileChange, changing, checked
from kagkit.adapters.codec.with_git import refuse_while_git_writes
from kagkit.adapters.store.dump_lines import file_of
from kagkit.adapters.store.file_tables import TIME_LINE
from kagkit.adapters.store.import_files import (
    FileImport, deletions_in, keep_gone, lines_in_database, lines_of_times, numbers_there, says_same, settle, settle_times,
)
from kagkit.adapters.store.living import SAME, WRITTEN, NotLiving, end_rows, put_sum
from kagkit.adapters.store.look import ALL, LivingUnit, Where, moves_in, rows_about
from kagkit.adapters.store.rows import Writing
from kagkit.adapters.store.stamps import Stamp, blob_of, kept, migrations, placed, staged, untouched
from kagkit.adapters.store.stored_text import unquoted
from kagkit.adapters.store.sync import apply, difference
from kagkit.domain import former_names
from kagkit.domain.disclosure import KIND_COLUMNS
from kagkit.domain.faults import RowsRefused
from kagkit.domain.model import TABLE_ORDER, DumpState, Rows, row_pk_tuple
from kagkit.domain.redaction import Refusal
from kagkit.domain.removal import Deletions
from kagkit.domain.row_hash import parse_row_key, row_key_for_row
from kagkit.domain.row_time import SINCE, TIMED_TABLES, by_key
from kagkit.domain.row_uids import NUMBERED, key_of
from kagkit.ports.protocols import Clock
from kagkit.ports.rows import Change, Key, Row, Why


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

    def _with_new(self, table: str, rows: list[Row], where: Where = ALL) -> list[Row]:
        if not (new := self._new[table]):
            return rows
        came = [dict(row) for row in new.values() if row is not None and all(row[c] in values for c, values in where.items())]
        return sorted([*(row for row in rows if row_pk_tuple(table, row) not in new), *came], key=lambda row: row_pk_tuple(table, row))

    def _rows(self, table: str, where: Where = ALL) -> list[Row]:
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
        if {path.name for path in migrations(self._files)} != moves_in(self._known):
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
        stored, seen = rows_about(self._stored, keys), rows_about(self._rows, keys)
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
        return DumpState(rows, "", [], times, self.notes(), uids=uids)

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
