"""Which files of the dumps changed, told without opening those that did not.

A file is opened when its size, times or place on the disk are others than the last time, or when it was looked at so soon after
its last change that another change could have the same time. What it holds has git's own number for it (`blob`), so the same
content under other times is no change. No command uses this module yet.
"""

from __future__ import annotations

import hashlib
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import peewee as pw

_SECOND = 1_000_000_000
_STEP = 20_000_000  # no file system in use that has fractions of a second counts in larger steps
_LARGEST = 2**63 - 1


class DumpFile(pw.Model):
    """What was seen of a file when its content was last read."""

    name = pw.TextField(primary_key=True)
    size = pw.IntegerField()
    mtime_ns = pw.IntegerField()
    ctime_ns = pw.IntegerField()
    inode = pw.TextField()  # Windows has numbers that no INTEGER holds
    blob = pw.TextField()
    seen_ns = pw.IntegerField()

    class Meta:
        table_name = "dump_file"
        legacy_table_names = False
        strict_tables = True


class Stamp(NamedTuple):
    """The columns of DumpFile without the name."""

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
        each file that we write is renamed into its place. A time that somebody put back shows in `ctime_ns`."""
        step = _STEP if self.mtime_ns % _SECOND else 2 * _SECOND
        return self.seen_ns - self.mtime_ns >= step


@dataclass(frozen=True)
class Found:
    """`stamps`: of all files there are, for `keep`, in one transaction with the rows that `contents` brings.
    `contents`: the bytes of each file that is new or holds something else. `gone`: files that were there the last time."""

    stamps: dict[str, Stamp]
    contents: dict[str, bytes]
    gone: frozenset[str]

    @property
    def changed(self) -> frozenset[str]:
        return self.gone | self.contents.keys()


def blob_of(data: bytes) -> str:
    """The id that git gives this content, with the line ends it stores."""
    content = data.replace(b"\r\n", b"\n")
    return hashlib.sha1(b"blob %d\0" % len(content) + content, usedforsecurity=False).hexdigest()


_EMPTY = blob_of(b"")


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
    return Stamp(there.st_size, min(there.st_mtime_ns, _LARGEST), min(there.st_ctime_ns, _LARGEST), str(there.st_ino), "", seen_ns)


def look(folder: Path, known: Mapping[str, Stamp], now: Callable[[], int]) -> Found:
    """The files of the dumps beside what is known of them, by the names of their tables.

    The clock is read before the files, and the stamp of a file before its content: a change in between shows the next time."""
    seen_ns = now()
    stamps: dict[str, Stamp] = {}
    contents: dict[str, bytes] = {}
    for path in sorted(folder.glob("*.sql")):
        here, before = _look_at(path, seen_ns), known.get(path.stem)
        if here is None:
            continue
        if before is not None and before.trusted and before.same_file(here):
            stamps[path.stem] = before
            continue
        data = path.read_bytes()
        stamps[path.stem] = here = here._replace(blob=blob_of(data))
        if before is None or before.blob != here.blob:
            contents[path.stem] = data
    return Found(stamps, contents, frozenset(known.keys() - stamps.keys()))


def state_of(stamps: Mapping[str, Stamp]) -> str:
    """The fingerprint of all files. One that is empty says what one that is not there says."""
    told = hashlib.sha256()
    for name, stamp in sorted(stamps.items()):
        if stamp.blob != _EMPTY:
            told.update(f"{name}\0{stamp.blob}\0".encode())
    return told.hexdigest()


def make_table(db: pw.Database) -> None:
    pw.SchemaManager(DumpFile, db).create_all(safe=True)


def kept(db: pw.Database) -> dict[str, Stamp]:
    fields = [getattr(DumpFile, name) for name in Stamp._fields]
    return {name: Stamp(*said) for name, *said in DumpFile.select(DumpFile.name, *fields).tuples().execute(db)}


def keep(db: pw.Database, stamps: Mapping[str, Stamp]) -> None:
    """Writes what differs from what is kept. The caller has the transaction: a stamp without the rows of its file would hide them."""
    before = kept(db)
    if gone := before.keys() - stamps.keys():
        DumpFile.delete().where(DumpFile.name.in_(sorted(gone))).execute(db)
    if new := [{"name": name, **stamp._asdict()} for name, stamp in stamps.items() if before.get(name) != stamp]:
        others = [getattr(DumpFile, name) for name in Stamp._fields]
        DumpFile.insert_many(new).on_conflict(conflict_target=[DumpFile.name], preserve=others).execute(db)
