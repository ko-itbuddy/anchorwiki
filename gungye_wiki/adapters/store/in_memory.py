"""The living database of a wiki that has no place on the disk for it: `cache = "null"`, or a cache that cannot be used.

It is the same database, filled by the same importer from the same files, and it ends with the process. Nothing of it reaches the disk.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import AbstractContextManager, ExitStack, closing
from pathlib import Path
from typing import TYPE_CHECKING, Any

from gungye_wiki.adapters.store.living import LivingDatabase
from gungye_wiki.adapters.store.one_opening import Opening, alone
from gungye_wiki.domain.pack_schema import Pack

if TYPE_CHECKING:
    from gungye_wiki.adapters.store.rows import Writing


class InMemory(LivingDatabase):
    """Each connection works on a copy of what was committed last, so nobody waits for another and each sees one state. Two that write at
    once have the lock of the SQL files, as with a file: a change alone, an import with others that read the same files."""

    def __init__(self, pack: Pack) -> None:
        super().__init__(Path(), pack)
        self.path = Path(":memory:")
        self._committed = b""

    def _connect(self, checks: bool = True) -> sqlite3.Connection:
        conn = sqlite3.connect(":memory:", isolation_level=None)
        if self._committed:  # page by page: `serialize` of a connection that was itself deserialized leaves out what is not committed yet
            with closing(sqlite3.connect(":memory:")) as held:
                held.deserialize(self._committed)
                held.backup(conn)
        conn.execute("PRAGMA temp_store = MEMORY")
        conn.execute(f"PRAGMA foreign_keys = {'ON' if checks else 'OFF'}")
        return conn

    def _open(self, checks: bool = True) -> sqlite3.Connection:
        return self._connect(checks)

    def _opening(self) -> AbstractContextManager[Opening]:
        return alone(self._open)  # it has the rows as they were when it was opened

    def even_when_damaged(self, work: Callable[[], Any]) -> Any:
        return work()  # no other program reaches it

    def clean(self) -> None:
        """Words that were taken out lie in no file."""

    def ready(self, unit: ExitStack[bool | None], db: Writing) -> ExitStack[bool | None]:
        def commit() -> None:
            self._committed = db.connection().serialize()

        db.after_commit(commit)
        return unit.pop_all()
