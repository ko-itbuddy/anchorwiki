"""A write puts its rows into SQLite first: what breaks a rule never reaches the SQL files."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, closing, nullcontext
from pathlib import Path
from typing import Any

from kagkit.adapters.store.living import LivingDatabase, NotLiving
from kagkit.adapters.store.sqlite_store import faults_of
from kagkit.domain.derived import compute_fingerprint
from kagkit.domain.faults import RowsRefused
from kagkit.domain.links import without_links
from kagkit.domain.model import TABLE_ORDER, Rows, row_pk_tuple
from kagkit.domain.pack_schema import Pack
from kagkit.domain.record_date import RowTimes


class RowsFirst:
    """`folder` gives the place of the living database, None where nothing may be kept: then the rows are checked in memory."""

    def __init__(self, folder: Callable[[], Path | None], pack: Pack) -> None:
        self._folder, self._pack = folder, pack

    def __call__(
        self, stored: Rows, rows: Rows, uids: Mapping[Any, int], dates: RowTimes | None, state: str, write: Callable[[], None],
    ) -> None:
        """`write` puts the files in place, whose state is `state` then. It is called when the rows stand in the open transaction and
        keep every rule. The caller holds the lock of the files. RowsRefused: a new fault, and nothing was written anywhere."""
        transaction = self._take(stored, rows, uids, dates, compute_fingerprint(self._pack.raw_fingerprint, state))
        written = False
        try:
            with transaction:
                write()
                written = True
        except sqlite3.Error:  # the files are the original: once they are written, the next command brings the database up
            if not written:
                raise

    def look(self, stored: Rows, rows: Rows) -> None:
        """Asked before anything is begun. RowsRefused: every fault that the new and changed rows have by themselves."""
        own, changed = without_links(rows), {}
        for table in TABLE_ORDER:
            had = stored.by_key(table)
            if new := [row for row in own.table(table) if had.get(row_pk_tuple(table, row)) != row]:
                changed[table] = new
        if not changed:
            return
        from kagkit.adapters.store.checks import RowChecks  # with Pydantic: a write that changes nothing needs none

        with closing(RowChecks(self._pack)) as checks:
            if faults := checks.look(changed)[1]:
                raise RowsRefused([fault.reason for fault in faults])

    def database(self) -> LivingDatabase | None:
        folder = self._folder()
        return None if folder is None else LivingDatabase(folder, self._pack)

    def _take(self, stored: Rows, rows: Rows, uids: Mapping[Any, int], dates: RowTimes | None, fingerprint: str) -> AbstractContextManager[Any]:
        """The open transaction, or nothing to end: then the files are written without the database, which takes the rows in later."""
        database = self.database()
        if database is not None:
            try:
                return database.take(rows, fingerprint, uids, dates)[0]
            except (RowsRefused, NotLiving, sqlite3.OperationalError):
                pass  # whether the fault is new is seen below
        if faults := faults_of(rows, self._pack):
            # A fault of before does not stop a write: it may be the one that repairs another.
            before = set(faults_of(stored, self._pack))
            if new := [f for f in faults if f not in before]:
                raise RowsRefused(new)
        return nullcontext()
