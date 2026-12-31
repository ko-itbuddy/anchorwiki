"""What breaks a rule never reaches the SQL files, and where the rows of a wiki are held while its commands work with them."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING

from gungye_wiki.adapters.store.living import LivingDatabase
from gungye_wiki.adapters.store.local_text import COLUMN, TABLE
from gungye_wiki.adapters.store.sqlite_store import faults_of
from gungye_wiki.domain.faults import RowsRefused
from gungye_wiki.domain.links import without_links
from gungye_wiki.domain.model import TABLE_ORDER, Rows, row_pk_tuple
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.ports.protocols import DumpCodec

if TYPE_CHECKING:
    from gungye_wiki.adapters.codec.document_cache import DocumentCache


class RowsFirst:
    """`folder` gives the place of the living database, None where nothing may be kept."""

    def __init__(
        self, folder: Callable[[], Path | None], pack: Pack, *,
        document_cache: DocumentCache | None = None,
        restore_documents: Callable[[DumpCodec, str], list[str]] | None = None,
    ) -> None:
        self._folder, self.pack = folder, pack
        self.document_cache, self.restore_documents = document_cache, restore_documents
        self._memory: LivingDatabase | None = None
        self._disk: tuple[Path, LivingDatabase] | None = None

    def __call__(self, stored: Rows, rows: Rows) -> None:
        """RowsRefused: a new fault. One of before does not stop a write: it may be the one that repairs another."""
        if faults := faults_of(rows, self.pack):
            before = set(faults_of(stored, self.pack))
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
        from gungye_wiki.adapters.store.checks import RowChecks  # with Pydantic: a write that changes nothing needs none

        with closing(RowChecks(self.pack)) as checks:
            faults = checks.look(changed)[1]
        # A passage whose text this computer lacks may change in everything else; a new one brings its text.
        lacked = {row["chunk_id"] for row in stored.table(TABLE) if row[COLUMN] is None} if TABLE in changed else set()
        lack = {row["chunk_id"] for row in changed.get(TABLE, ()) if row[COLUMN] is None} & lacked
        if faults := [fault for fault in faults if (fault.table, fault.column) != (TABLE, COLUMN) or fault.key not in lack]:
            raise RowsRefused([fault.reason for fault in faults])

    def databases(self, in_change: bool = False) -> list[LivingDatabase]:
        """The places for the rows, the best one first: in the cache, then in memory, which always serves. A change holds the one that it
        works on, so who looks at the stored rows `in_change` gets the last."""
        from gungye_wiki.adapters.store.in_memory import InMemory

        folder = None if in_change else self._folder()
        self._memory = self._memory or InMemory(self.pack)
        if folder is None:
            return [self._memory]
        if self._disk is None or self._disk[0] != folder:
            self._disk = (folder, LivingDatabase(folder, self.pack))
        return [self._disk[1], self._memory]
