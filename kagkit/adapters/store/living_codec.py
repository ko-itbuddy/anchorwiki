"""The codec of one wiki as its commands have it: rows are found and changed in its living database.

The SQL files answer in its place where there is no database for them: no place for it (`cache = "null"`, a cache that nobody can write),
one that cannot be held, or files that it refuses. Then the codec over the files says what it says of them.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import AbstractContextManager, ExitStack, contextmanager
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kagkit.adapters.codec import units
from kagkit.adapters.codec.sqldump import Known, SqlDumpCodec
from kagkit.adapters.store.first import RowsFirst
from kagkit.adapters.store.living import BeingChanged, LivingDatabase, NotLiving
from kagkit.adapters.store.look import LivingUnit, look
from kagkit.domain.model import DumpState, Rows
from kagkit.domain.record_date import RecordDate, record_dates
from kagkit.domain.redaction import Refusal
from kagkit.domain.removal import Deletions
from kagkit.domain.row_hash import parse_row_key
from kagkit.domain.row_time import SINCE
from kagkit.domain.stale_note import Seen
from kagkit.ports.protocols import Clock
from kagkit.ports.rows import Change, Look, Why

if TYPE_CHECKING:  # a question whose database is up to date imports no more than it needs
    from kagkit.adapters.store.import_files import FileImport


class LivingCodec:
    """`files`: the codec over the files. It has the rules of a write, and does what is asked of the files themselves: the check,
    a move of ids, the history. `first` knows the place of the database and the pack whose rules it keeps."""

    def __init__(self, files: SqlDumpCodec, first: RowsFirst, clock: Clock) -> None:
        self._files, self._first, self._clock = files, first, clock

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):  # `copy` asks for these before there is a `_files`
            raise AttributeError(name)
        return getattr(self._files, name)

    def checked_by(self, first: RowsFirst) -> LivingCodec:
        """This codec for rows that keep the rules of another pack than the one it was made for."""
        return LivingCodec(self._files.checked_by(first), first, self._clock)

    def _database(self, dump_dir: str) -> LivingDatabase | None:
        return self._first.database() if Path(dump_dir).is_dir() else None

    def way(self, database: LivingDatabase, dump_dir: str) -> FileImport:
        from kagkit.adapters.store.import_files import FileImport

        return FileImport(database, Path(dump_dir), lambda: self._files.reading(dump_dir))

    @contextmanager
    def _living(self, dump_dir: str, tables: tuple[str, ...] = ()) -> Iterator[LivingUnit | None]:
        """None where the files have to answer."""
        with ExitStack() as held:
            unit = None
            # In a change of its own the database is held by the change, and the files are still what it began with.
            if not units.is_changing(dump_dir) and (database := self._database(dump_dir)) is not None:
                files = Path(dump_dir)
                current = database.up_to_date(files, lambda: self._files.reading(dump_dir), lambda: self.way(database, dump_dir).bring_up())
                try:
                    unit = held.enter_context(look(current, files, self._clock, tables))
                except BeingChanged:
                    raise
                except (NotLiving, sqlite3.Error, ValueError):  # what is wrong with the files, their own reader says
                    pass
            yield unit

    @contextmanager
    def look(self, dump_dir: str, *tables: str) -> Iterator[Look]:
        with self._living(dump_dir, tables) as unit:
            if unit is not None:
                yield unit
                return
        with self._files.look(dump_dir, *tables) as over_files:
            yield over_files

    def change(self, dump_dir: str) -> AbstractContextManager[Change]:
        if (database := self._database(dump_dir)) is None:
            return self._files.change(dump_dir)
        from kagkit.adapters.store.unit import change

        return change(self.way(database, dump_dir), self._files, Path(dump_dir), self._clock)

    def read(self, dump_dir: str) -> Rows:
        with self.look(dump_dir) as unit:
            return unit.everything()

    def write(
        self, dump_dir: str, rows: Rows, by_hand: Collection[tuple[str, tuple[Any, ...]]] = (), moved: Mapping[str, Collection[str]] | None = None,
        restored: Mapping[str, tuple[str | None, str | None]] | None = None, deletions: Deletions | None = None, seen: Seen = Seen(), whole: bool = False,
    ) -> tuple[Refusal, ...]:
        with self.change(dump_dir) as unit:
            unit.become(rows)
            return unit.keep(Why(by_hand, moved, restored, deletions, seen, whole))

    def load(self, dump_dir: str, known: Callable[[str], Known | None] | None = None) -> DumpState:
        """With `known` from the database, which has the rows of its state. Without it the files themselves are asked for."""
        if known is not None:
            with self._living(dump_dir) as unit:
                if unit is not None:
                    return unit.state()
        return self._files.load(dump_dir, known)

    def fingerprint(self, dump_dir: str) -> str:
        with self._living(dump_dir) as unit:
            return self._files.fingerprint(dump_dir) if unit is None else unit.mark()

    def refuse_newer(self, dump_dir: str) -> None:
        with self._living(dump_dir) as unit:
            if unit is None:  # the database takes no such row
                self._files.refuse_newer(dump_dir)

    def record_dates(self, dump_dir: str, keys: Collection[str], now: datetime) -> dict[str, RecordDate]:
        with self._living(dump_dir) as unit:
            if unit is None:
                return self._files.record_dates(dump_dir, keys, now)
            return record_dates(keys, unit.about([parse_row_key(key) for key in keys]), unit.times({*keys, SINCE}), now)

    def notes(self, dump_dir: str) -> dict[str, str]:
        with self._living(dump_dir) as unit:
            return self._files.notes(dump_dir) if unit is None else unit.notes()
