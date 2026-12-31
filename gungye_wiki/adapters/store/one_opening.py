"""One opening of the living database for all the looks of a command: `with one_opening():` around it.

Every look still asks whether the files are those that the database holds. Only what cannot have changed is not done again: opening the
file, and the sum over all its pages while SQLite says that nobody wrote. Outside that block each look opens the database for itself.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path

from gungye_wiki.adapters.store.stamps import Stamp


@dataclass
class Opening:
    conn: sqlite3.Connection
    file: tuple[int, int] | None = None  # which file it has open: another one may take its name
    version: int | None = None  # the `data_version` of what was last read of it
    stamps: dict[str, Stamp] | None = None  # of the files that it holds, at that version; None: not read yet
    whole: bool = False  # its pages were found as they were written, at that version
    lent: bool = False

    def is_as_before(self) -> bool:
        """Inside a transaction. Not so: somebody else wrote, and what is noted here of the other state is gone."""
        version = self.conn.execute("PRAGMA data_version").fetchone()[0]
        if version != self.version:
            self.version, self.stamps, self.whole = version, None, False
            return False
        return True


@dataclass
class _Command:
    thread: int  # a connection serves the thread alone that opened it
    openings: dict[tuple[Path, str], Opening] = field(default_factory=dict)  # by the file, and by what the rows in it have to be made


_COMMAND: ContextVar[_Command | None] = ContextVar("gungye_wiki_one_opening", default=None)


@contextmanager
def one_opening() -> Iterator[None]:
    if _COMMAND.get() is not None:
        yield
        return
    command = _Command(threading.get_ident())
    token = _COMMAND.set(command)
    try:
        yield
    finally:
        _COMMAND.reset(token)
        for opening in command.openings.values():
            opening.conn.close()


def _mine() -> dict[tuple[Path, str], Opening] | None:
    command = _COMMAND.get()
    return command.openings if command is not None and command.thread == threading.get_ident() else None


def _file(path: Path) -> tuple[int, int] | None:
    try:
        found = path.stat()
    except OSError:
        return None
    return found.st_dev, found.st_ino


@contextmanager
def alone(connect: Callable[[], sqlite3.Connection]) -> Iterator[Opening]:
    with closing(connect()) as conn:
        yield Opening(conn)


@contextmanager
def lent(path: Path, made_by: str, connect: Callable[[], sqlite3.Connection]) -> Iterator[Opening]:
    """The opening of this command, or one for this block alone: outside a command, and inside another look, which sees its own state."""
    openings = _mine()
    key = path, made_by
    kept = openings.get(key) if openings is not None else None
    if openings is None or (kept is not None and kept.lent):
        with alone(connect) as opening:
            yield opening
        return
    if kept is None or kept.file is None or kept.file != _file(path):
        let_go(path)
        before = _file(path)
        kept = openings[key] = Opening(connect())
        kept.file = before if before == _file(path) else None  # None fits no file, so the next look opens it again
    kept.lent = True
    try:
        yield kept
    except BaseException:  # its transaction may still be open
        kept.lent = False
        let_go(path)
        raise
    kept.lent = False


def let_go(path: Path) -> None:
    """Before the file is written anew or taken away: Windows does neither while it is open here."""
    openings = _mine() or {}
    for key in [key for key, opening in openings.items() if key[0] == path and not opening.lent]:
        openings.pop(key).conn.close()
