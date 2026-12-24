"""The port `rows` served from the living database: SQLite finds the rows, and no SQL file is opened that is as it was.

The text of deleted rows stands in the files alone, so `deletions` reads them, when there is a deletion. No command uses this module
yet.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Iterable, Iterator
from contextlib import contextmanager, suppress
from functools import cached_property
from pathlib import Path
from typing import Any

import peewee as pw

from kagkit.adapters.codec.deletions import TABLE as DELETED, moved_in
from kagkit.adapters.codec.sqldump import state_in
from kagkit.adapters.codec.units import Asked, looking
from kagkit.adapters.store.dump_lines import COLUMNS
from kagkit.adapters.store.file_tables import TIME_LINE
from kagkit.adapters.store.import_files import FileImport, says_same
from kagkit.adapters.store.living import FORM_ERRORS, rows_in
from kagkit.adapters.store.opened import among, ask
from kagkit.adapters.store.read_models import BUILD_INFO, VIEW, cols
from kagkit.adapters.store.stamps import blob_of, kept, migrations, state_of, unchanged
from kagkit.domain.model import SIDE_SPECS, TABLE_ORDER, TABLE_SPECS, Rows, row_pk_tuple
from kagkit.domain.removal import Deletions
from kagkit.domain.row_time import by_key
from kagkit.domain.stored_tables import walk
from kagkit.ports.protocols import Clock
from kagkit.ports.rows import Key, Row

_TIME_LINE: Any = TIME_LINE  # the stubs of Peewee know no column of it


class LivingUnit(Asked):
    """`conn`: a transaction that sees one state of the rows, also those of links to other wikis."""

    def __init__(self, conn: sqlite3.Connection, files: Path, clock: Clock, only: tuple[str, ...] = ()) -> None:
        super().__init__(only)
        self._conn, self._files, self._clock = conn, files, clock

    def _rows(self, table: str, *where: Any) -> list[Row]:
        """Copies, in the order of the key."""
        view, (names, key) = VIEW[table], TABLE_SPECS[table]
        query = view.select(*cols(table)).order_by(*(getattr(view, c) for c in key))
        return [dict(zip(names, line)) for line in ask(self._conn, query.where(*where) if where else query)]

    def get(self, table: str, key: Key) -> Row | None:
        self._is_key(table, key)
        found = self._rows(table, *(getattr(VIEW[table], c) == value for c, value in zip(TABLE_SPECS[table][1], key)))
        return found[0] if found else None

    def find(self, table: str, **where: Any) -> list[Row]:
        return self._rows(table, *(_one_of(getattr(VIEW[table], c), values) for c, values in self._wanted(table, where).items()))

    def about(self, keys: Collection[tuple[str, Key]]) -> Rows:
        self._whole()

        def with_keys(table: str, wanted: Collection[Key]) -> Iterable[Row]:
            first = TABLE_SPECS[table][1][0]  # an index begins with it
            return (row for row in self._rows(table, _one_of(getattr(VIEW[table], first), {k[0] for k in wanted})) if row_pk_tuple(table, row) in wanted)

        return walk(keys, with_keys, lambda table, named: self._rows(table, _one_of(VIEW[table].row_key, named)))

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
        if told := ask(self._conn, BUILD_INFO.select(BUILD_INFO.value).where(BUILD_INFO.key == FORM_ERRORS)).fetchone():
            return list(json.loads(told[0]))
        there = any(ask(self._conn, VIEW[table].select(pw.SQL("1")).limit(1)).fetchone() for table in TABLE_ORDER)
        return [] if there or not says_same(self._conn) else ["empty input"]  # not the same: all rows there are are hidden

    def deletions(self) -> Deletions:
        """The stored ones, with what a merge has brought beside them. That stands in any file; without it `deleted_row` says all."""
        known = kept(self._conn)
        names = [name for name in known if name in COLUMNS and (name == DELETED or not says_same(self._conn))]
        paths = {name: self._files / f"{name}.sql" for name in names}
        state = None
        with suppress(FileNotFoundError):
            files = {name: path.read_bytes() for name, path in paths.items()}
            if all(blob_of(data) == known[name].blob for name, data in files.items()):
                state = state_in(self._files, files, tuple(COLUMNS))
        moved = {path.name: path for path in migrations(self._files)}
        if state is None or moved.keys() != {name for name in known if name.endswith(".json")} or not all(unchanged(path, known[name]) for name, path in moved.items()):
            raise ValueError(f"the files in {self._files} were changed while this was read; run this again")
        return moved_in(state, self._clock)


def _one_of(column: Any, values: Collection[Any]) -> Any:
    given = sorted(value for value in values if value is not None)
    # NOT NULL is said for `parent_id`: without it SQLite reads all passages for a list of parents.
    found = column == given[0] if len(given) == 1 else column.is_null(False) & column.in_(among(given))
    return found if None not in values else found | column.is_null() if given else column.is_null()


@contextmanager
def look(way: FileImport, files: Path, clock: Clock, tables: tuple[str, ...]) -> Iterator[LivingUnit]:
    with looking(str(files)), way.up_to_date() as conn:
        yield LivingUnit(conn, files, clock, tables)
