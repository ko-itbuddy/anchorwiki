"""Another KB of the user's list, read as files in its folder.

It may have come from anyone. So nothing is written, locked or finished there, no program is started,
no link is followed, sizes have a limit, and a message never repeats what a file holds or where it lies:
an answer that quotes it may go to other people.
"""

from __future__ import annotations

import os
import stat
import time
import tomllib
from pathlib import Path

from kagkit.adapters.codec.sqldump import rows_in
from kagkit.adapters.peers import read_list
from kagkit.domain.disclosure import Peer
from kagkit.domain.model import DUMP_FORMATS, TABLE_SPECS, Rows
from kagkit.domain.peer_items import PeerReading, items_of
from kagkit.domain.peers import Identity, ListedKB, identity_of, identity_problems

TABLES = ("node", "evidence", "review")  # what an item is made of
MAX_SETTINGS = 64 * 1024
MAX_DUMPS = 256 * 1024 * 1024  # all files that are read of one KB
EMPTY = "its dumps are empty: no item is recorded there"
_TRIES, _PAUSE = 5, 0.1
_NEWER = "it was written by a newer version of AnchorWiki; update this one"


class _NotRead(Exception):
    """The reason, in words of this program only."""


class PeerFolders:
    """Each KB is read once, so that everything one command says of it is of the same moment."""

    def __init__(self) -> None:
        self._read: dict[str, PeerReading] = {}

    def read(self, name: str) -> PeerReading:
        if name not in self._read:
            self._read[name] = _reading(name)
        return self._read[name]


def _reading(name: str) -> PeerReading:
    try:
        entry = next((kb for kb in read_list() if kb.name == name), None)
    except ValueError:
        return PeerReading(Peer(name, "", problem="your list of knowledge bases cannot be used; run: uv run scripts/peers.py list"))
    if entry is None:
        return PeerReading(Peer(name, "", problem="it is not on your list of knowledge bases on this machine"))
    return read_folder(entry)


def read_folder(entry: ListedKB) -> PeerReading:
    who = Identity()
    try:
        kb = Path(entry.path).resolve()
        if not kb.is_dir():
            raise _NotRead("its folder is not there")
        who = _settings(kb, entry)
        items, whole = items_of(Rows(_tables(kb)))
        return PeerReading(Peer(entry.name, entry.id, who.visibility, path=entry.path), items, whole)
    except _NotRead as exc:
        problem = str(exc)
    except Exception as exc:  # noqa: BLE001  # whatever a file made go wrong, it was not read; its words stay out
        problem = f"its files cannot be used ({type(exc).__name__})"
    return PeerReading(Peer(entry.name, entry.id, who.visibility, problem, entry.path))


def _settings(kb: Path, entry: ListedKB) -> Identity:
    try:
        data = tomllib.loads(_bytes_of(kb, "kb.toml", MAX_SETTINGS).decode("utf-8"))
    except (ValueError, RecursionError):
        raise _NotRead("its kb.toml is not valid") from None
    if identity_problems(data.get("kb")):
        raise _NotRead("its kb.toml does not say properly who it is")
    who = identity_of(data.get("kb"))
    if who.id != entry.id:
        raise _NotRead("another KB lies in its folder now (the id differs)")
    if data.get("codec", "sqldump") not in tuple(DUMP_FORMATS):
        raise _NotRead(_NEWER)
    return who


def _tables(kb: Path) -> dict[str, list[dict[str, object]]]:
    files = _settled(kb)
    if not any(files.values()):
        raise _NotRead(EMPTY)
    try:
        return rows_in(files)
    except ValueError as exc:  # names a table and a line, never what stands there
        raise _NotRead(f"its dumps are not what AnchorWiki writes: {exc}") from None


def _settled(kb: Path) -> dict[str, bytes]:
    """The files of one moment. A write replaces them one after another."""
    dumps = _folder_of(kb, "dumps")
    if any(path.suffix == ".sql" and path.stem not in TABLE_SPECS for path in _listed(dumps)):
        raise _NotRead(_NEWER)
    waits = False
    for attempt in range(_TRIES):
        if attempt:
            time.sleep(_PAUSE)
        before = _marks(dumps)
        if waits := _write_waits(kb):
            continue
        files, left = {}, MAX_DUMPS
        for table in TABLES:
            files[table] = _bytes_of(dumps, f"{table}.sql", left)
            left -= len(files[table])
        if _marks(dumps) == before and not _write_waits(kb):
            return files
    raise _NotRead(
        "a write there is not finished; the next command in that KB finishes it" if waits else "it is being written at this moment"
    )


def _write_waits(kb: Path) -> bool:
    return os.path.lexists(_folder_of(kb, ".state", needed=False) / "dumps-journal" / "COMMIT")


def _listed(folder: Path) -> list[Path]:
    try:
        return list(folder.iterdir())
    except OSError as exc:
        raise _NotRead(f"its folder {folder.name} cannot be read ({type(exc).__name__})") from None


def _marks(folder: Path) -> list[tuple[int, int, int] | None]:
    """Changes when one of the files is replaced or written."""
    found: list[tuple[int, int, int] | None] = []
    for table in TABLES:
        try:
            now = os.lstat(folder / f"{table}.sql")
            found.append((now.st_ino, now.st_size, now.st_mtime_ns))
        except OSError:
            found.append(None)
    return found


def _folder_of(kb: Path, name: str, needed: bool = True) -> Path:
    folder = kb / name
    if folder.resolve() != folder:  # `kb` is resolved, so a link, or a junction of Windows, is what differs
        raise _NotRead(f"its folder {name} is a link, and links are not followed in a KB of someone else")
    if needed and not folder.is_dir():
        raise _NotRead(f"its folder {name} is not there")
    return folder


def _bytes_of(folder: Path, name: str, limit: int) -> bytes:
    path = folder / name
    if path.is_symlink():
        raise _NotRead(f"its {name} is a link, and links are not followed in a KB of someone else")
    # Without waiting: what lies there may be a pipe that nobody writes to.
    flags = os.O_RDONLY | sum(getattr(os, flag, 0) for flag in ("O_NOFOLLOW", "O_NONBLOCK", "O_BINARY", "O_CLOEXEC"))
    try:
        if path.is_dir():
            raise _NotRead(f"its {name} is not a file")
        with os.fdopen(os.open(path, flags), "rb") as file:
            if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                raise _NotRead(f"its {name} is not a file")
            data = file.read(limit + 1)
    except FileNotFoundError:
        raise _NotRead(f"its {name} is not there") from None
    except OSError as exc:
        raise _NotRead(f"its {name} cannot be read ({type(exc).__name__})") from None
    if len(data) > limit:
        raise _NotRead(f"its {name} is larger than this program reads of another KB")
    return data
