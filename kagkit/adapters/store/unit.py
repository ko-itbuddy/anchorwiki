"""Rows changed through the living database.

A change puts its rows into SQLite, which refuses what breaks a rule, then the changed files into place, and then it commits. Where
one place for the database does not serve, the next one does. Only files that break a rule are changed without it: so a wiki that a
merge has broken can be repaired.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator, Sequence
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import replace
from pathlib import Path
from typing import Any


from kagkit.adapters.codec.journal import _replace, with_ids
from kagkit.adapters.codec.sqldump import Beside, refuse_newer, side_rows
from kagkit.adapters.codec.units import Ending, changing, checked, refuse_other
from kagkit.adapters.codec.with_git import refuse_while_git_writes
from kagkit.adapters.store.dump_lines import file_of
from kagkit.adapters.store.file_tables import TIME_LINE
from kagkit.adapters.store.import_files import (
    FileImport, deletions_in, keep_gone, lines_of_times, numbers_there, rows_with_lines, says_same, settle, settle_times,
)
from kagkit.adapters.store.living import SAME, WRITTEN, NotLiving, end_rows, put_sum
from kagkit.adapters.store.look import ALL, LivingUnit, Where, rows_about
from kagkit.adapters.store.opened import told
from kagkit.adapters.store.refused import any_refused
from kagkit.adapters.store.rows import Writing
from kagkit.adapters.store.stamps import Stamp, blob_of, kept, migrations, placed, staged, untouched
from kagkit.adapters.store.stored import passages_beside
from kagkit.adapters.store.stored_text import unquoted
from kagkit.adapters.store.sync import apply, difference
from kagkit.domain import former_names
from kagkit.domain.disclosure import KIND_COLUMNS
from kagkit.domain.faults import ChangedMeanwhile
from kagkit.domain.model import TABLE_ORDER, DumpState, Rows, row_pk_tuple
from kagkit.domain.passage_time import DATES_OF_PASSAGES, document_of_passage, keys_of
from kagkit.domain.redaction import Refusal
from kagkit.domain.removal import Deletions
from kagkit.domain.row_hash import parse_row_key, row_key_for_row
from kagkit.domain.row_time import SINCE, TIMED_TABLES, by_key
from kagkit.domain.row_uids import NUMBERED, key_of
from kagkit.domain.table_files import by_table, digits_of, name_of, path_of
from kagkit.domain.table_parts import laid_out
from kagkit.ports.protocols import Clock
from kagkit.ports.rows import Change, Key, Row, Why


class LivingChange(Ending, LivingUnit):
    """`begun`: the one transaction of this change, from its first reading to `keep`. `others`: where it can be made if `way` fails.
    The caller has the lock of the files."""

    def __init__(
        self, way: FileImport, others: Sequence[FileImport], codec: Any, files: Path, clock: Clock, begun: tuple[ExitStack[bool | None], Writing],
    ) -> None:
        self._unit, self._db = begun
        super().__init__(self._db.connection(), files, clock, dump_format=way.dump_format)
        self._refused = any_refused(self._opened)
        self._way, self._others, self._codec = way, others, codec
        self._mark = self.mark()  # of the state that whoever changes it sees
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

    def become(self, rows: Rows, *, of: str) -> None:
        self._going_on()
        refuse_other(of, self._mark)
        stored = super().everything()
        for table in TABLE_ORDER:
            had, now = stored.by_key(table), rows.by_key(table)
            self._new[table] = {**{key: dict(row) for key, row in now.items() if had.get(key) != row}, **dict.fromkeys(had.keys() - now.keys())}

    # Keeping

    def keep(self, why: Why = Why()) -> tuple[Refusal, ...]:
        self._going_on()
        try:
            with with_ids(self._files, why.ids):
                return self._keep(replace(why, ids=None))
        finally:
            self.end()

    def _keep(self, why: Why) -> tuple[Refusal, ...]:
        self._known, self._tidy = kept(self._conn), told(self._conn, SAME) == [WRITTEN]
        around, new = self._around()
        self._codec.look_at_new(around.rows, new)
        if not self._moves_are(self._known):  # a table of moved ids has come: the deletions follow it
            return self._anew([self._way, *self._others], why)
        alone, files = self._is_enough(around, why), dict[str, bytes | None]()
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
            if alone and numbers_there(self._conn, set(beside.uids.values()) - set(state.uids.values())):
                alone = False
                continue
            for table in KIND_COLUMNS:
                for row in rows.table(table):
                    refuse_newer(table, row)
            try:
                if self._refused:
                    self._codec.refuse_new_faults(state.rows, rows)
                with unquoted(self._way.database.path):
                    files = self._into_sqlite(state, rows, beside, alone)
                break
            except (sqlite3.IntegrityError, OverflowError, ValueError):
                if not alone:
                    raise
                alone = False  # all rows go in anew then, which tells every one that is refused
                self._begin_again()
            except (sqlite3.Error, NotLiving):  # no room, or held for too long
                return self._anew(self._others, why)
        if files:
            self._write(files, bool(why.restored))
        return tuple(refused)

    def _begin_again(self) -> None:
        self._take_back()
        self._unit, self._db = self._way.begin()
        self._opened = self._db.connection()
        refuse_other(self._mark, self.mark())
        self._known, self._tidy = kept(self._conn), told(self._conn, SAME) == [WRITTEN]
        self.__dict__.pop("_all", None)  # the rows that this has read before

    def _anew(self, ways: Sequence[FileImport], why: Why) -> tuple[Refusal, ...]:
        """The same change, in the first of these places that takes it."""
        self.end()
        unit = _begun(ways, self._codec, self._files, self._clock)
        try:
            refuse_other(self._mark, unit.mark())
            for table, new in self._new.items():
                unit.put(table, [row for row in new.values() if row is not None])
                unit.take(table, [key for key, row in new.items() if row is None])
            return unit.keep(why)
        finally:
            unit.end()

    # What the rules look at

    def _is_enough(self, around: DumpState, why: Why) -> bool:
        """Whether the rules need no more than the changed rows and what is around them. They do where names move or a row comes back, for
        notes on a text that any evidence may cite, while rows are refused, until a line says that all rows have times, and after a change that no write of ours made."""
        others = why.moved or why.restored or why.deletions is not None or why.seen.differs or around.notes or self._codec.attaches
        return not others and not self._refused and SINCE in around.times and self._tidy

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
        dated = self._way.dump_format in DATES_OF_PASSAGES and bool(self._new["chunk"])
        if dated:  # the others of their documents say whether the line of the document is true of the new ones
            ids = {key[0] for key in self._new["chunk"]}
            changed = [*self._stored("chunk", {"chunk_id": ids}), *(row for row in self._new["chunk"].values() if row is not None)]
            keys |= {key_of("chunk", row) for row in passages_beside(self._conn, set(map(document_of_passage, changed)))}
        stored, seen = rows_about(self._stored, keys), rows_about(self._rows, keys)
        before, after = {}, {}
        for table, new in self._new.items():
            had = stored.by_key(table)
            others = [row for key, row in {**had, **seen.by_key(table)}.items() if key not in new]
            before[table] = _sorted(table, [*others, *(had[key] for key in new if key in had)])
            after[table] = _sorted(table, [*others, *(row for row in new.values() if row is not None)])
        was, now = Rows.in_order(before), Rows.in_order(after)
        names = set[str]()
        for table, row in ((table, row) for rows in (was, now) for table in TIMED_TABLES for row in rows.table(table)):
            with suppress(ValueError):  # a name that no row can have: the rules say so
                names.add(row_key_for_row(table, row))
        names |= keys_of([*was.table("chunk"), *now.table("chunk")]) if dated else set()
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
        uids = {**held.uids, **state.uids} if held.beside else state.uids  # a row that a deletion hides keeps the number of its line
        return DumpState(state.rows, "", [], state.times, state.notes, held.deletions, held.beside, uids)

    # SQLite, then the files

    def _into_sqlite(self, state: DumpState, rows: Rows, beside: Beside, alone: bool) -> dict[str, bytes | None]:
        """Puts the rows into the open transaction and gives the files that say something else then, by their places; None: this one goes."""
        same = says_same(self._conn)
        gone = state.deletions if beside.gone is None else Deletions(beside.gone, state.deletions.moves)
        after = DumpState(rows, "", [], by_key(beside.times.values()), beside.notes, gone, uids=beside.uids)
        if alone:
            self._put_alone(state, after)
        else:
            self._take_back()
            self._unit = self._way.become(after, self._begun, self._refused)
        tables = {t for t in TABLE_ORDER if state.rows.table(t) != rows.table(t)} | {key[0] for key, _ in state.uids.items() ^ beside.uids.items()}
        files: dict[str, bytes | None] = {}
        there = by_table(self._known)
        for table in (t for t in TABLE_ORDER if not same or t in tables or t not in there):
            files |= self._if_other(table)
        for table, lines in side_rows(beside, state).items():
            files |= self._changed_files(table, lines)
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

    def _if_other(self, table: str) -> dict[str, bytes | None]:
        return self._changed_files(table, rows_with_lines(self._db.connection(), table, self._way.dump_format))

    def _changed_files(self, table: str, rows: list[tuple[Row, str]]) -> dict[str, bytes | None]:
        """The files of this table that do not stand there already as these lines make them, and those that go because it is divided
        otherwise now. No file of former names until there is one."""
        there = by_table(self._known).get(table, [])
        found: dict[str, bytes | None] = {}
        files = laid_out(table, rows, digits_of(there[0]) if there else 0, self._way.dump_format)
        for name, data in ((name, file_of(lines)) for name, lines in files.items()):
            known = self._known.get(name)
            if known.blob != blob_of(data) if known else bool(data) or name != former_names.TABLE:
                found[path_of(name)] = data
        return found | {path_of(name): None for name in there if name not in files}

    def _write(self, files: dict[str, bytes | None], restores: bool) -> None:
        """From the mark in the journal on the write holds. What fails after it is no error of the write: the next command reads the files."""
        db, way, folder, known = self._db, self._way, self._files, self._known
        stamps: dict[str, Stamp] = {}

        def look_again(journal: Path) -> None:
            stamps.update(staged(journal, {str(name_of(path)): blob_of(data) for path, data in files.items() if data is not None}, way.clock))
            refuse_while_git_writes(folder)
            if not untouched(folder, known, migrations(folder)):
                raise ChangedMeanwhile(f"the files in {folder} changed while this was written; nothing was written, run this again")

        others: list[str] = []
        written = False
        unit, self._unit = self._unit, ExitStack()
        try:
            with unit:
                folder.mkdir(parents=True, exist_ok=True)
                _replace(folder, self._codec.tables, files, look_again, {path_of(name): stamp.blob for name, stamp in known.items()}, restores=restores)
                written = True
                now, others = placed(folder, stamps)
                stay = {name: stamp for name, stamp in known.items() if files.get(path_of(name), b"") is not None}
                way.say(db, {**stay, **now}, WRITTEN)
                put_sum(db.connection())
        except sqlite3.Error:
            if not written:
                raise
        if others:
            raise ValueError(f"{', '.join(map(path_of, others))} in {folder}: another program replaced this file just after it was "
                             "written, so its new rows may be missing there; look at the file, then make the change again")


def _sorted(table: str, rows: list[Row]) -> list[Row]:
    return sorted(rows, key=lambda row: row_pk_tuple(table, row))


def _begun(ways: Sequence[FileImport], codec: Any, files: Path, clock: Clock) -> LivingChange:
    """In the first place that serves."""
    for at, way in enumerate(ways):
        try:
            return LivingChange(way, ways[at + 1:], codec, files, clock, way.begin())
        except (NotLiving, sqlite3.Error):
            if way is ways[-1]:
                raise
    raise NotLiving("no place for the rows")


@contextmanager
def change(ways: Sequence[FileImport], codec: Any, files: Path, clock: Clock) -> Iterator[Change]:
    """`ways`: into the databases that can take the rows, the best one first. `codec`: the one over the files, with the lock and the rules
    of a write."""
    with changing(codec, str(files)):
        unit = _begun(ways, codec, files, clock)
        try:
            yield unit
        finally:
            unit.end()
