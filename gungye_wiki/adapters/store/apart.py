"""The rows of a wiki that is not the one in use, from the database that its own commands keep.

Nothing is written, there or here: no lock is taken in that wiki, and its database is not brought up. Where that does not hold the
state of the files, the files answer (`files_apart`)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.codec.deletions import TABLE as DELETED
from gungye_wiki.adapters.codec.journal import _journal_dir
from gungye_wiki.adapters.codec.sqldump import Apart, files_apart
from gungye_wiki.adapters.store.living import NAME, fits, made_here, rows_in, says_same
from gungye_wiki.adapters.store.opened import told
from gungye_wiki.adapters.store.stamps import blob_of, kept, migrations, state_of, still
from gungye_wiki.adapters.vcs.inside import refuse_kb_link
from gungye_wiki.domain.table_files import path_of, table_of
from gungye_wiki.ports.protocols import Clock
from gungye_wiki.ports.rows import Look


@contextmanager
def _of_these_files(folder: Path, dumps: Path) -> Iterator[sqlite3.Connection | None]:
    """The database in `folder`, where it holds what these files say, each row of them, and nothing of a write waits to be moved."""
    with closing(sqlite3.connect(f"{(folder / NAME).resolve().as_uri()}?mode=rw", uri=True, timeout=1.0, isolation_level=None)) as conn:
        conn.execute("BEGIN")
        [made_by] = told(conn, "made_by")
        known = kept(conn) if made_by and made_by.startswith(made_here()) else {}
        same = bool(known) and says_same(conn) and all(stamp.trusted for stamp in known.values())
        yield conn if same and not _journal_dir(dumps).exists() and still(dumps, known, migrations(dumps)) and fits(conn.serialize()) else None


@dataclass(frozen=True)
class StoredApart:
    """What `Apart` says of the same state."""

    folder: Path
    dumps: Path
    state: str

    def mark(self) -> str:
        return self.state

    def rows(self, *only: str) -> dict[str, list[dict[str, Any]]]:
        with _of_these_files(self.folder, self.dumps) as conn:
            known = {} if conn is None else kept(conn)
            files = {
                name: (self.dumps / path_of(name)).read_bytes()
                for name in known
                if table_of(name) == DELETED or table_of(name).startswith(f"{DELETED}_")
            }  # their text is in no database
            if conn is None or state_of(known) != self.state or any(blob_of(data) != known[name].blob for name, data in files.items()):
                raise ValueError("it changed while it was read; run this again")
            held = Apart(files, {}).rows(*only)
            for table, rows in rows_in(conn, only or None)[0].to_dict().items():
                if rows and (not only or table in only):
                    held[table] = [*rows, *held.get(table, ())]
            return held


def rows_apart(kb_dir: Path, folder: Path | None) -> Apart | StoredApart:
    """`folder`: the place of its living database, None where it has none."""
    for name in ("dumps", ".state"):
        refuse_kb_link(kb_dir, name)
    dumps = kb_dir / "dumps"
    if folder is not None:
        try:
            with _of_these_files(folder, dumps) as conn:
                if conn is not None:
                    return StoredApart(folder, dumps, state_of(kept(conn)))
        except sqlite3.Error:  # none that this program can use now
            pass
    return files_apart(kb_dir)


@contextmanager
def look_apart(kb_dir: Path, folder: Path, clock: Clock, dump_format: str) -> Iterator[Look | None]:
    """The database in `folder`, for what only it knows. None where it does not hold the state of the files."""
    from gungye_wiki.adapters.store.look import LivingUnit  # a question to other wikis needs none

    with _of_these_files(folder, kb_dir / "dumps") as conn:
        yield None if conn is None else LivingUnit(conn, kb_dir / "dumps", clock, dump_format=dump_format)
