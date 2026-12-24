"""What breaks a rule never reaches the SQL files, and where the rows of a wiki are held while its commands work with them."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from kagkit.adapters.store.living import LivingDatabase
from kagkit.adapters.store.sqlite_store import faults_of
from kagkit.domain.faults import RowsRefused
from kagkit.domain.links import without_links
from kagkit.domain.model import TABLE_ORDER, Rows, row_pk_tuple
from kagkit.domain.pack_schema import Pack


class RowsFirst:
    """`folder` gives the place of the living database, None where nothing may be kept."""

    def __init__(self, folder: Callable[[], Path | None], pack: Pack) -> None:
        self._folder, self._pack = folder, pack
        self._memory: LivingDatabase | None = None

    def __call__(self, stored: Rows, rows: Rows) -> None:
        """RowsRefused: a new fault. One of before does not stop a write: it may be the one that repairs another."""
        if faults := faults_of(rows, self._pack):
            before = set(faults_of(stored, self._pack))
            if new := [f for f in faults if f not in before]:
                raise RowsRefused(new)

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

    def databases(self, in_change: bool = False) -> list[LivingDatabase]:
        """The places for the rows, the best one first: in the cache, then in memory, which always serves. A change holds the one that it
        works on, so who looks at the stored rows `in_change` gets the last."""
        from kagkit.adapters.store.in_memory import InMemory

        folder = None if in_change else self._folder()
        self._memory = self._memory or InMemory(self._pack)
        return [*([] if folder is None else [LivingDatabase(folder, self._pack)]), self._memory]
