"""The port `rows` read from the living database: SQLite finds the rows, and no SQL file is opened that is as it was.

The text of deleted rows stands in the files alone, so `deletions` reads them, when there is a deletion. Every question imports this
module, so what only some of them need is imported where it is used.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Iterable, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager, suppress
from functools import cached_property
from pathlib import Path
from typing import Any

import peewee as pw

from kagkit.adapters.codec.deletions import TABLE as DELETED, moved_in
from kagkit.adapters.codec.sqldump import state_in
from kagkit.adapters.codec.units import Asked, looking
from kagkit.adapters.store.living import FORM_ERRORS, rows_in, says_same, times_in
from kagkit.adapters.store.opened import among, ask
from kagkit.adapters.store.read_models import BUILD_INFO, VIEW, cols
from kagkit.adapters.store.refused import any_refused, refused_in, with_refused
from kagkit.adapters.store.stamps import Stamp, blob_of, kept, migrations, state_of, unchanged
from kagkit.domain.model import SIDE_SPECS, TABLE_ORDER, TABLE_SPECS, DumpState, Rows, row_pk_tuple
from kagkit.domain.record_date import all_times
from kagkit.domain.removal import Deletions
from kagkit.domain.row_time import by_key
from kagkit.domain.row_uids import key_of
from kagkit.domain.stale_note import noticed
from kagkit.domain.stored_tables import walk
from kagkit.domain.table_files import digits_of, path_of, table_of
from kagkit.domain.table_parts import file_of_row
from kagkit.ports.protocols import Clock
from kagkit.ports.rows import Key, Row, Tried

Where = Mapping[str, Collection[Any]]  # column -> the values that a row may have there
ALL: Where = {}


class LivingUnit(Asked):
    """`conn`: a transaction that sees one state of the rows, also those of links to other wikis."""

    def __init__(self, conn: sqlite3.Connection, files: Path, clock: Clock, only: tuple[str, ...] = (), dump_format: str = "sqldump-4") -> None:
        super().__init__(only)
        self._format = dump_format
        self._opened, self._files, self._clock = conn, files, clock
        self._numbers: dict[tuple[str, Key], int] = {}  # of the rows that were asked for

    @property
    def _conn(self) -> sqlite3.Connection:
        return self._opened

    def _stored(self, table: str, where: Where = ALL) -> list[Row]:
        """Copies, in the order of the key. Rows that are refused are among them: the wiki has them, and a person has to see and repair them."""
        view, (names, key) = VIEW[table], TABLE_SPECS[table]
        query = view.select(view.uid, *cols(table)).order_by(*(getattr(view, c) for c in key))
        if where:
            query = query.where(*(_asked(view, c, values) for c, values in where.items()))
        found = []
        for uid, *line in ask(self._conn, query):
            found.append(row := dict(zip(names, line)))
            self._numbers[key_of(table, row)] = uid
        beside = [r for r in refused_in(self._conn, [table]) if all(r.row[c] in values for c, values in where.items())]
        self._numbers |= {key_of(table, r.row): r.uid for r in beside}
        return with_refused(table, found, beside) if beside else found

    def _rows(self, table: str, where: Where = ALL) -> list[Row]:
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
        return rows_about(self._rows, keys)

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
        from kagkit.adapters.store.file_tables import TIME_LINE

        self._whole()
        columns = SIDE_SPECS["row_time"][0]
        line: Any = TIME_LINE  # the stubs of Peewee know no column of it
        query = line.select(*(getattr(line, c) for c in columns)).order_by(pw.SQL("rowid"))
        return by_key(dict(zip(columns, x)) for x in ask(self._conn, query if keys is None else query.where(_one_of(line.row_key, set(keys)))))

    def format_errors(self) -> list[str]:
        self._whole()
        if (told := self._told(FORM_ERRORS)) is not None:
            return list(json.loads(told))
        there = any_refused(self._conn) or any(ask(self._conn, VIEW[table].select(pw.SQL("1")).limit(1)).fetchone() for table in TABLE_ORDER)
        return [] if there or not says_same(self._conn) else ["empty input"]  # not the same: all rows there are are hidden

    def refused(self) -> list[tuple[str, str, str]]:
        digits = {table_of(name): digits_of(name) for name in kept(self._conn)}
        return [(path_of(file_of_row(r.table, r.row, digits.get(r.table, 0))), "|".join(map(str, row_pk_tuple(r.table, r.row))), r.reason) for r in refused_in(self._conn)]

    def missing_texts(self) -> list[Row]:
        self._named("chunk")
        return self._rows("chunk", {"text": {None}})

    def texts_tried(self) -> list[Tried]:
        from kagkit.adapters.store.texts import tried_in

        return tried_in(self._conn)

    def notes(self) -> dict[str, str]:
        self._whole()
        columns = SIDE_SPECS["note"][0]
        return noticed(dict(zip(columns, line)) for line in self._conn.execute(f"SELECT {', '.join(columns)} FROM note"))

    def state(self) -> DumpState:
        """All at once, with the settled times of the rows. Of deletions, lines of times and format errors it says nothing."""
        rows = self.everything()
        dates = all_times(rows, self.times()) if any_refused(self._conn) else times_in(self._conn)  # the table has none of a refused row
        return DumpState(rows, self.mark(), [], notes=self.notes(), uids=self.uids(), dates=dates)

    def whole(self) -> DumpState:
        held = self._in_files()
        return DumpState(self.everything(), self.mark(), self.format_errors(), self.times(), self.notes(), held.deletions, held.beside, self.uids())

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
        from kagkit.adapters.store.dump_lines import COLUMNS

        known = kept(self._conn)
        names = [name for name in known if (table := table_of(name)) in COLUMNS and (table == DELETED or not says_same(self._conn))]
        paths = {name: self._files / path_of(name) for name in names}
        state = None
        with suppress(FileNotFoundError):
            files = {name: path.read_bytes() for name, path in paths.items()}
            if all(blob_of(data) == known[name].blob for name, data in files.items()):
                state = state_in(self._files, files, tuple(COLUMNS), self._format)
        if state is None or not self._moves_are(known):
            raise ValueError(f"the files in {self._files} were changed while this was read; run this again")
        return state

    def _moves_are(self, known: Mapping[str, Stamp]) -> bool:
        """Whether the tables of moved ids are those that the database knows."""
        moved = {path.name: path for path in migrations(self._files)}
        return moved.keys() == {name for name in known if name.endswith(".json")} and all(unchanged(path, known[name]) for name, path in moved.items())


def rows_about(rows: Any, keys: Collection[tuple[str, Key]]) -> Rows:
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
    """The view gives the name of a parent, and no index knows that there is none: the stored row has its number, or nothing. A `text` is
    asked for only where it is missing (None): the numbers of those rows come from their index, whatever order is wanted."""
    if name not in ("parent_id", "text"):
        return _one_of(getattr(view, name), values)
    from kagkit.adapters.store.models import MODELS

    chunk: Any = MODELS["chunk"]
    if name == "text":
        return view.uid.in_(chunk.select(chunk.uid).where(chunk.text.is_null()))
    parent = chunk.alias()
    found = chunk.parent.in_(parent.select(parent.uid).where(_one_of(parent.chunk_id, {value for value in values if value is not None})))
    return view.uid.in_(chunk.select(chunk.uid).where(found | chunk.parent.is_null() if None in values else found))


@contextmanager
def look(
    opened: AbstractContextManager[sqlite3.Connection], files: Path, clock: Clock, tables: tuple[str, ...], dump_format: str = "sqldump-4",
) -> Iterator[LivingUnit]:
    """`opened`: `LivingDatabase.up_to_date`."""
    with looking(str(files)), opened as conn:
        yield LivingUnit(conn, files, clock, tables, dump_format)
