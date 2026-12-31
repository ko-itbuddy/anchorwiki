"""Which files of the dumps changed, told without opening those that did not.

A file is opened when its size, times or place on the disk are others than the last time, or when it was looked at so soon after
its last change that another change could have the same time. What it holds has git's own number for it (`blob`), so the same
content under other times is no change.
"""

from __future__ import annotations

import hashlib
import sqlite3
import stat
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from gungye_wiki.adapters.system.change_time import changed_ns
from gungye_wiki.adapters.codec.on_disk import files_in
from gungye_wiki.adapters.codec import compression
from gungye_wiki.domain.table_files import path_of, staged_as

_SECOND = 1_000_000_000
_STEP = 20_000_000  # no file system in use that has fractions of a second counts in larger steps
_LARGEST = 2**63 - 1


class Stamp(NamedTuple):
    """What was seen of a file when its content was last read: the columns of `dump_file` without the name."""

    size: int
    mtime_ns: int
    ctime_ns: int
    inode: str
    blob: str
    seen_ns: int

    def same_file(self, other: Stamp) -> bool:
        return self[:4] == other[:4]

    @property
    def trusted(self) -> bool:
        """Whether a later change must show in the times. The time of the content alone counts: a rename renews `ctime_ns`, and
        each file that we write is renamed into its place. A time that somebody put back shows in `ctime_ns`,
        and where the disk does not tell that one (0) no stamp is trusted."""
        step = _STEP if self.mtime_ns % _SECOND else 2 * _SECOND
        return self.ctime_ns != 0 and self.seen_ns - self.mtime_ns >= step


@dataclass(frozen=True)
class Found:
    """`stamps`: of all files there are, for `keep_stamps`, in one transaction with the rows that `contents` brings.
    `contents`: the bytes of each file that is new or holds something else. `gone`: files that were there the last time."""

    stamps: dict[str, Stamp]
    contents: dict[str, bytes]
    gone: frozenset[str]
    modes: dict[str, str] = field(default_factory=dict)

    @property
    def changed(self) -> frozenset[str]:
        return self.gone | self.contents.keys()


def blob_of(data: bytes) -> str:
    """The id that git gives this content, with the line ends it stores."""
    content = data.replace(b"\r\n", b"\n")
    return hashlib.sha1(b"blob %d\0" % len(content) + content, usedforsecurity=False).hexdigest()


EMPTY = blob_of(b"")
LOCAL_PASSAGES = "local_passages"
DUMP_POLICY = "dump_policy"


def with_passages(state: str, local: str | None) -> str:
    return hashlib.sha256(f"{state}:{local}".encode("ascii")).hexdigest() if local else state


def clock_at(path: Path) -> Callable[[], int]:
    """The clock of the file system: the time that a file of ours gets there now. It has to stand on the disk of the dumps, for a
    server has another clock than this machine. Where it cannot be written the time is 0, and no stamp is trusted."""
    def now() -> int:
        if path.is_symlink():
            raise ValueError(f"{path.name} is a link; it must be a file of its own")
        try:
            path.touch()
            return path.stat().st_mtime_ns
        except OSError:
            return 0
    return now


def _look_at(path: Path, seen_ns: int) -> Stamp | None:
    """The stamp of a file, its blob still open; None where there is none."""
    try:
        there = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(there.st_mode):
        raise ValueError(f"{path.name} is a link; a dump must be a file of its own")
    if not stat.S_ISREG(there.st_mode):
        return None
    return Stamp(there.st_size, min(there.st_mtime_ns, _LARGEST), min(changed_ns(path, there), _LARGEST), str(there.st_ino), "", seen_ns)


def _files(folder: Path, beside: Iterable[Path]) -> dict[str, Path]:
    return files_in(folder) | {path.name: path for path in sorted(beside)}


def migrations(folder: Path) -> list[Path]:
    """The tables of moved ids, which say what the keys in `deleted_row` mean."""
    return list(folder.parent.glob("id-migration-*.json"))


def still(folder: Path, known: Mapping[str, Stamp], beside: Iterable[Path]) -> bool:
    """Whether there are these files and no others, none of them changed since its stamp was taken. None is opened."""
    there = {name: here for name, path in _files(folder, beside).items() if (here := _look_at(path, 0)) is not None}
    return there.keys() == known.keys() and all(known[name].same_file(here) for name, here in there.items())


def unchanged(path: Path, known: Stamp) -> bool:
    """Whether a file holds what it held when its stamp was taken. It is opened only where the stamp cannot tell."""
    here = _look_at(path, 0)
    return here is not None and (
        known.trusted and known.same_file(here) or blob_of(compression.read_dump(path)) == known.blob
    )


def untouched(folder: Path, known: Mapping[str, Stamp], beside: Iterable[Path]) -> bool:
    """`still`, where the same content under other times is no change either."""
    there = {name: path for name, path in _files(folder, beside).items() if path.is_file()}
    return there.keys() == known.keys() and all(unchanged(path, known[name]) for name, path in there.items())


def staged(journal: Path, blobs: Mapping[str, str], now: Callable[[], int]) -> dict[str, Stamp]:
    """The stamps of files that we have just written there. Waits until a change after this must show in their times, where the times
    are fine enough for that to be soon."""
    seen_ns, found = now(), {name: here for name in blobs if (here := _look_at(journal / staged_as(path_of(name)), 0)) is not None}
    newest = max((here.mtime_ns for here in found.values()), default=0)
    if newest % _SECOND and seen_ns:
        for _ in range(10):
            left = newest + _STEP - seen_ns
            if not (0 < left <= _STEP):
                break
            time.sleep(left / _SECOND)
            seen_ns = now()
    return {name: here._replace(blob=blobs[name], seen_ns=seen_ns) for name, here in found.items()}


def placed(folder: Path, staged: Mapping[str, Stamp]) -> tuple[dict[str, Stamp], list[str]]:
    """The stamps of these files in their place, and the names of those that somebody else has replaced since. Such a file keeps the
    stamp of ours, which no longer fits it: whoever looks next reads it."""
    stamps, others = {}, []
    for name, ours in staged.items():
        here = _look_at(folder / path_of(name), ours.seen_ns)
        same = here is not None and (here.size, here.mtime_ns, here.inode) == (ours.size, ours.mtime_ns, ours.inode)
        stamps[name] = ours._replace(ctime_ns=here.ctime_ns) if same and here is not None else ours._replace(seen_ns=0)
        if not same:
            others.append(name)
    return stamps, others


def look(folder: Path, known: Mapping[str, Stamp], now: Callable[[], int], beside: Iterable[Path] = ()) -> Found:
    """The files of the dumps beside what is known of them, by their names (`domain/table_files.py`). `beside`: other files that say what the
    rows are, by their whole names; they are no part of `state_of`.

    The clock is read before the files, and the stamp of a file before its content: a change in between shows the next time."""
    seen_ns = now()
    stamps: dict[str, Stamp] = {}
    contents: dict[str, bytes] = {}
    modes: dict[str, str] = {}
    for name, path in _files(folder, beside).items():
        here, before = _look_at(path, seen_ns), known.get(name)
        if here is None:
            continue
        if before is not None and before.trusted and before.same_file(here):
            stamps[name] = before
            continue
        data, modes[name] = compression.read_dump_with_mode(path)
        stamps[name] = here = here._replace(blob=blob_of(data))
        if before is None or before.blob != here.blob:
            contents[name] = data
    return Found(stamps, contents, frozenset(known.keys() - stamps.keys()), modes)


def state_of(stamps: Mapping[str, Stamp]) -> str:
    """The fingerprint of the files of all tables."""
    return state_of_blobs({name: stamp.blob for name, stamp in stamps.items() if "." not in name})


def state_of_blobs(blobs: Mapping[str, str]) -> str:
    """The same from table -> what its file holds. One that is empty says what one that is not there says."""
    told = hashlib.sha256()
    for name, blob in sorted(blobs.items()):
        if blob != EMPTY:
            told.update(f"{name}\0{blob}\0".encode())
    return told.hexdigest()


def kept(conn: sqlite3.Connection) -> dict[str, Stamp]:
    """The stamps in the table `dump_file`."""
    from gungye_wiki.adapters.store.opened import ask  # with Peewee: who reads files alone needs none
    from gungye_wiki.adapters.store.read_models import DUMP_FILE

    return {name: Stamp(*said) for name, *said in ask(conn, DUMP_FILE.select(DUMP_FILE.name, *(getattr(DUMP_FILE, c) for c in Stamp._fields)))}
