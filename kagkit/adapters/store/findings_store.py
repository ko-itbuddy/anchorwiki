"""What checking a view has found, by kind and key: beside the rows, in a file of its own.

It is no part of the store of the rows, because a SELECT of a caller must not reach what review refuted."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Collection, Iterable
from contextlib import closing
from pathlib import Path
from typing import Any

from kagkit.adapters.store.stored_text import unquoted


class FindingsStore:
    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self._read: tuple[tuple[int, ...], sqlite3.Connection] | None = None  # which file, and its copy in memory

    def write_findings(self, found: Iterable[tuple[str, str, Any]]) -> None:
        """Puts a new file in place of the old one; one key of a kind is given once."""
        from kagkit.adapters.store.built_tables import FINDING
        from kagkit.adapters.store.rows import Writing, add, make_tables

        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = self.path.with_suffix(".tmp")
        new.unlink(missing_ok=True)
        try:
            with closing(sqlite3.connect(new, isolation_level=None)) as conn:
                db = Writing(conn)
                with db.atomic():
                    make_tables(db, [FINDING])
                    add(db, FINDING, ((kind, key, json.dumps(said, ensure_ascii=False)) for kind, key, said in found))
            os.replace(new, self.path)
        finally:
            new.unlink(missing_ok=True)

    def findings(self, kind: str, keys: Collection[str] | None = None) -> dict[str, Any]:
        """Key -> what was found of this kind; `keys` None: all of them."""
        sql, given = "SELECT key, said FROM finding WHERE kind = ?", [kind]
        if keys is not None:
            sql += " AND key IN (SELECT value FROM json_each(?))"
            given.append(json.dumps(sorted(set(keys)), ensure_ascii=False))
        with unquoted(self.path):
            return {key: json.loads(said) for key, said in self._in_memory().execute(sql + " ORDER BY key", given)}

    def _in_memory(self) -> sqlite3.Connection:
        """The file is read once and not kept open: a question asks key by key, and Windows deletes no folder with an open file."""
        now = self.path.stat()
        which = (now.st_ino, now.st_size, now.st_mtime_ns)
        if self._read is None or self._read[0] != which:
            copy = sqlite3.connect(":memory:")
            with closing(sqlite3.connect(self.path)) as conn:
                conn.backup(copy)
            if self._read is not None:
                self._read[1].close()
            self._read = which, copy
        return self._read[1]
