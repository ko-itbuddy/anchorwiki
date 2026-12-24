"""A write puts its rows into SQLite first: what breaks a rule never reaches the SQL files."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any

from kagkit.adapters.store.living import LivingDatabase, NotLiving, Taken
from kagkit.adapters.store.sqlite_store import faults_of
from kagkit.domain.derived import compute_fingerprint
from kagkit.domain.faults import RowsRefused
from kagkit.domain.links import without_links
from kagkit.domain.model import Rows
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
        taken = self._take(without_links(stored), without_links(rows), uids, dates, compute_fingerprint(self._pack.raw_fingerprint, state))
        try:
            write()
        except BaseException:
            if taken is not None:
                taken.undo()
            raise
        if taken is not None:
            with suppress(sqlite3.Error):  # the files are the original and they are written: the next command brings the database up
                taken.keep()

    def _take(self, stored: Rows, rows: Rows, uids: Mapping[Any, int], dates: RowTimes | None, fingerprint: str) -> Taken | None:
        """None: the files are written without the database, which takes the rows in later."""
        folder = self._folder()
        if folder is not None:
            try:
                return LivingDatabase(folder, self._pack).take(rows, fingerprint, uids, dates)
            except (RowsRefused, NotLiving, sqlite3.OperationalError):
                pass  # whether the fault is new is seen below
        if faults := faults_of(rows, self._pack):
            # A fault of before does not stop a write: it may be the one that repairs another.
            before = set(faults_of(stored, self._pack))
            if new := [f for f in faults if f not in before]:
                raise RowsRefused(new)
        return None
