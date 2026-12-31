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

from gungye_wiki.adapters.codec.deletions import TABLE as DELETED, moved_in
from gungye_wiki.adapters.codec.sqldump import state_in
from gungye_wiki.adapters.codec.units import Asked, looking
from gungye_wiki.adapters.store.living import FORM_ERRORS, rows_in, says_same, times_in
from gungye_wiki.adapters.store.opened import CHUNK_SIZE, ask, ask_in_cached, chunks_of, numbered, told
from gungye_wiki.adapters.store.read_models import NOTE, VIEW
from gungye_wiki.adapters.store.refused import any_refused, refused_in, with_refused
from gungye_wiki.adapters.store.stamps import LOCAL_PASSAGES, Stamp, blob_of, kept, migrations, state_of, unchanged, with_passages
from gungye_wiki.domain.model import DEFAULT_FORMAT, SIDE_SPECS, TABLE_ORDER, TABLE_SPECS, DumpFormatError, DumpState, Rows, row_pk_tuple
from gungye_wiki.domain.record_date import all_times
from gungye_wiki.domain.removal import Deletions
from gungye_wiki.domain.row_time import by_key
from gungye_wiki.domain.row_uids import key_of
from gungye_wiki.domain.stale_note import noticed
from gungye_wiki.domain.stored_tables import walk
from gungye_wiki.domain.table_files import digits_of, path_of, table_of
from gungye_wiki.domain.table_parts import file_of_row
from gungye_wiki.ports.protocols import Clock
from gungye_wiki.ports.rows import Key, Row, Tried

Where = Mapping[str, Collection[Any]]  # column -> the values that a row may have there
ALL: Where = {}


class LivingUnit(Asked):
    """`conn`: a transaction that sees one state of the rows, also those of links to other wikis."""

    def __init__(
        self, conn: sqlite3.Connection, files: Path, clock: Clock, only: tuple[str, ...] = (), dump_format: str = DEFAULT_FORMAT,
        database: Any = None,
    ) -> None:
        super().__init__(only)
        self._format = dump_format
        self._opened, self._files, self._clock = conn, files, clock
        self._database = database
        self._numbers: dict[tuple[str, Key], int] = {}  # of the rows that were asked for

    @property
    def _conn(self) -> sqlite3.Connection:
        return self._opened

    @cached_property
    def _refused_by_table(self) -> dict[str, list[Any]]:
        if not any_refused(self._conn):
            return {}
        grouped: dict[str, list[Any]] = {}
        for item in refused_in(self._conn):
            grouped.setdefault(item.table, []).append(item)
        return grouped

    def _stored(self, table: str, where: Where = ALL) -> list[Row]:
        """Copies, in the order of the key. Rows that are refused are among them: the wiki has them, and a person has to see and repair them."""
        batches = _where_batches(where)
        if not batches:
            return []
        if len(batches) == 1:
            found = numbered(self._conn, table, *(_asked(VIEW[table], c, values) for c, values in batches[0].items()), in_order=False)
            rows = sorted(found.values(), key=lambda row: row_pk_tuple(table, row))
        else:
            found = {}
            for batch in batches:
                found |= numbered(self._conn, table, *(_asked(VIEW[table], c, values) for c, values in batch.items()), in_order=False)
            rows = sorted(found.values(), key=lambda row: row_pk_tuple(table, row))
        self._numbers |= {key_of(table, row): uid for uid, row in found.items()}
        beside = [r for r in self._refused_by_table.get(table, ()) if all(r.row[c] in values for c, values in where.items())]
        self._numbers |= {key_of(table, r.row): r.uid for r in beside}
        return with_refused(table, rows, beside) if beside else rows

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
        if self._database is not None:
            return self._database.cached_rows_in(self._conn)
        return rows_in(self._conn)

    def everything(self) -> Rows:
        self._whole()
        return self._all[0]

    def uids(self) -> dict[tuple[str, Key], int]:
        self._whole()
        return dict(self._all[1])

    def mark(self) -> str:
        local, = told(self._conn, LOCAL_PASSAGES)
        return with_passages(state_of(kept(self._conn)), local)

    def times(self, keys: Collection[str] | None = None) -> dict[str, list[Row]]:
        from gungye_wiki.adapters.store.file_tables import TIME_LINE

        self._whole()
        columns = SIDE_SPECS["row_time"][0]
        line: Any = TIME_LINE  # the stubs of Peewee know no column of it
        if keys is None:
            query = line.select(*(getattr(line, c) for c in columns)).order_by(pw.SQL("rowid"))
            return by_key(dict(zip(columns, x)) for x in ask(self._conn, query))
        if not keys:
            return {}
        combined = ask_in_cached(self._conn, "time_line", ("rowid", *columns), "row_key", sorted(set(keys)))
        combined.sort(key=lambda x: x[0])
        return by_key(dict(zip(columns, x[1:])) for x in combined)

    def format_errors(self) -> list[str]:
        self._whole()
        if (said := told(self._conn, FORM_ERRORS)[0]) is not None:
            return list(json.loads(said))
        there = any_refused(self._conn) or any(ask(self._conn, VIEW[table].select(pw.SQL("1")).limit(1)).fetchone() for table in TABLE_ORDER)
        return [] if there or not says_same(self._conn) else ["empty input"]  # not the same: all rows there are are hidden

    def refused(self) -> list[tuple[str, str, str]]:
        digits = {table_of(name): digits_of(name) for name in kept(self._conn)}
        return [(path_of(file_of_row(r.table, r.row, digits.get(r.table, 0))), "|".join(map(str, row_pk_tuple(r.table, r.row))), r.reason) for r in refused_in(self._conn)]

    def written(self, table: str, digits: int) -> dict[str, list[str]]:
        """The lines that SQLite writes for each file of a table that is divided so."""
        from gungye_wiki.adapters.store.import_files import files_in_database

        return files_in_database(self._conn, table, digits, self._format)

    def written_whole(self) -> dict[str, bytes]:
        """`sqldump-6`: name -> the content that SQLite writes for each file but those of deletions."""
        from gungye_wiki.adapters.store.import_files import files_of_rows

        return files_of_rows(self._conn)

    def as_written(self) -> bool:
        """Whether the lines of the files are those that SQLite writes, in its order."""
        return says_same(self._conn)

    def missing_texts(self) -> list[Row]:
        self._named("chunk")
        return self._rows("chunk", {"text": {None}})

    def texts_tried(self) -> list[Tried]:
        from gungye_wiki.adapters.store.texts import tried_in

        return tried_in(self._conn)

    def notes(self) -> dict[str, str]:
        self._whole()
        return noticed(dict(zip(SIDE_SPECS["note"][0], line)) for line in ask(self._conn, NOTE.select()))

    def state(self) -> DumpState:
        """All at once, with the settled times of the rows. Of deletions, lines of times and format errors it says nothing."""
        rows = self.everything()
        dates = all_times(rows, self.times()) if any_refused(self._conn) else times_in(self._conn)  # the table has none of a refused row
        return DumpState(rows, self.mark(), [], notes=self.notes(), uids=self.uids(), dates=dates)

    def whole(self) -> DumpState:
        held = self._in_files()
        return DumpState(self.everything(), self.mark(), self.format_errors(), self.times(), self.notes(), held.deletions, held.beside, self.uids())

    def deletions(self) -> Deletions:
        """The stored ones, with what a merge has brought beside them."""
        return moved_in(self._in_files(), self._clock)

    def _in_files(self) -> DumpState:
        """The deletions with their text, and what a merge has brought beside them: that stands in any file, and without a merge
        `deleted_row` says all."""
        from gungye_wiki.adapters.store.dump_lines import COLUMNS

        known = kept(self._conn)
        subset = False
        if self._format == "sqldump-6":
            from gungye_wiki.adapters.codec.sqldump6 import is_sqldump6_table

            del_tables = frozenset({
                DELETED,
                f"{DELETED}_move",
                f"{DELETED}_item",
                f"{DELETED}_field",
                f"{DELETED}_filled",
                f"{DELETED}_migration",
            })
            subset = says_same(self._conn)
            names = [
                name for name in known
                if is_sqldump6_table(table := table_of(name)) and (table in del_tables or not subset)
            ]
        else:
            names = [name for name in known if (table := table_of(name)) in COLUMNS and (table == DELETED or not says_same(self._conn))]
        paths = {name: self._files / path_of(name) for name in names}
        state = None
        with suppress(FileNotFoundError):
            files = {name: path.read_bytes() for name, path in paths.items()}
            if all(blob_of(data) == known[name].blob for name, data in files.items()):
                try:
                    state = state_in(self._files, files, tuple(COLUMNS), self._format)
                except DumpFormatError:
                    if not subset:
                        raise
                    # Incomplete deletion files need the live tables to tell Rule (a) from Rule (b).
                    from gungye_wiki.adapters.codec.sqldump6 import is_sqldump6_table

                    all_names = [name for name in known if is_sqldump6_table(table_of(name))]
                    all_files = {name: (self._files / path_of(name)).read_bytes() for name in all_names}
                    if all(blob_of(data) == known[name].blob for name, data in all_files.items()):
                        state = state_in(self._files, all_files, tuple(COLUMNS), self._format)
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


def _where_batches(where: Where) -> list[dict[str, Collection[Any]]]:
    """Splits oversized `where` value collections into separate query dicts under `CHUNK_SIZE`."""
    if any(not values for values in where.values()):
        return []
    batches: list[dict[str, Collection[Any]]] = [{}]
    for col, values in where.items():
        has_null = None in values
        non_null = sorted(v for v in values if v is not None)
        if len(non_null) <= CHUNK_SIZE:
            pieces: list[Collection[Any]] = [values]
        else:
            pieces = list(chunks_of(non_null))
            if has_null:
                pieces.append([None])
        batches = [{**b, col: piece} for b in batches for piece in pieces]
    return batches


def _one_of(column: Any, values: Collection[Any]) -> Any:
    given = sorted(value for value in values if value is not None)
    if not given:
        return column.is_null()
    found = column == given[0] if len(given) == 1 else column.in_(given)
    return found if None not in values else found | column.is_null()


def _asked(view: Any, name: str, values: Collection[Any]) -> Any:
    """The view gives the name of a parent, and no index knows that there is none: the stored row has its number, or nothing. A `text` is
    asked for only where it is missing (None): the numbers of those rows come from their index, whatever order is wanted."""
    if name not in ("parent_id", "text"):
        return _one_of(getattr(view, name), values)
    from gungye_wiki.adapters.store.models import MODELS

    chunk: Any = MODELS["chunk"]
    if name == "text":
        return view.uid.in_(chunk.select(chunk.uid).where(chunk.text.is_null()))
    parent = chunk.alias()
    found = chunk.parent.in_(parent.select(parent.uid).where(_one_of(parent.chunk_id, {value for value in values if value is not None})))
    return view.uid.in_(chunk.select(chunk.uid).where(found | chunk.parent.is_null() if None in values else found))


@contextmanager
def look(
    opened: AbstractContextManager[sqlite3.Connection], files: Path, clock: Clock, tables: tuple[str, ...], dump_format: str = DEFAULT_FORMAT,
    database: Any = None,
) -> Iterator[LivingUnit]:
    """`opened`: `LivingDatabase.up_to_date`."""
    with looking(str(files)), opened as conn:
        yield LivingUnit(conn, files, clock, tables, dump_format, database=database)
