"""The two files of 0.8.3 in the cache folder, which stand beside those of today: its excerpts, and its living database of each wiki.

An installed 0.8.3 goes on with them, so nothing changes them in passing. A command that says a text is gone from this computer empties
them: the excerpts keep their tables, and the living database is made again from the wiki by the next command of 0.8.3."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from gungye_wiki.adapters.cache._paths import remove_inside
from gungye_wiki.adapters.system.any_link import is_link

EXCERPTS, ROWS = "cache.db", "rows.db"
_WAIT = 20.0


def _empty_excerpts(path: Path) -> bool:
    """Whether no excerpt is in the file afterwards, looked at with a connection of its own."""
    if is_link(path):
        return False
    if not path.is_file():
        return True
    at = f"{path.resolve().as_uri()}?mode=rw"
    with closing(sqlite3.connect(at, uri=True, timeout=_WAIT, isolation_level=None)) as conn:
        conn.execute("PRAGMA secure_delete = ON")  # a dropped text is overwritten, not only marked as free
        conn.execute("DELETE FROM cache_entry")
        conn.execute("VACUUM")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    with closing(sqlite3.connect(at, uri=True, timeout=_WAIT)) as conn:
        return conn.execute("SELECT count(*) FROM cache_entry").fetchone() == (0,)


def clear_former_files(base: Path, rows_folder: Path | None) -> list[Path]:
    """`base`: the cache folder; `rows_folder`: where the living databases of this wiki lie, None without a wiki: then only the excerpts,
    which all wikis share, are emptied. Returns the files that may still hold a text."""
    left = []
    try:
        whole = _empty_excerpts(base / EXCERPTS)
    except sqlite3.Error:  # in use for longer than the wait, or no database
        whole = False
    if not whole:
        left.append(base / EXCERPTS)
    if rows_folder is None:
        return left
    for name in (f"{ROWS}-wal", f"{ROWS}-shm", ROWS):
        try:
            gone = remove_inside(rows_folder, rows_folder / name)
        except ValueError:  # a link
            gone = False
        if not gone:
            left.append(rows_folder / name)
    return left
