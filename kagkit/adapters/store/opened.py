"""The connection of the SQLite store: every read of it comes through here."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from kagkit.adapters.store.stored_text import unquoted


class Opened:
    def __init__(self, db_path: str) -> None:
        self.db_path = Path(db_path)
        self._shared: sqlite3.Connection | None = None

    @contextmanager
    def reading(self) -> Iterator[None]:
        """Every read in this block uses one connection, and so sees one state of the file."""
        if self._shared is not None or not self.db_path.is_file():
            yield
            return
        with unquoted(self.db_path), closing(self._connect()) as conn:
            self._shared = conn
            try:
                yield
            finally:
                self._shared = None

    @contextmanager
    def _read(self) -> Iterator[sqlite3.Connection]:
        if self._shared is not None:
            yield self._shared
            return
        with unquoted(self.db_path), closing(self._connect()) as conn:
            yield conn

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.create_function("holds_text", 2, lambda held, part: str(part).lower() in str(held).lower(), deterministic=True)
        return conn
