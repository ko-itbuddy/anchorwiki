"""The lock of one KB: many may read its dumps at once, a write is alone.

The system gives a lock back when its process ends, however it ends, so a cut-off command blocks nobody.
It keeps no order among those that wait: readers that follow each other without a gap would hold off a write for ever.
So everyone goes through `dumps.turn` first. A write keeps it until it is done, and no new reader gets past it.

`git clean` deletes the folder of the lock while somebody holds it, and the next command locks a new file. So whoever got a lock looks
whether the file is still at its path, and a write looks once more before it counts (`refuse_lost_lock`).

Who may only read the folder of the KB takes the lock on the files that are there. Where there are none, or the disk has no locks, a reader
goes without: a write in that time is noticed at the end, and the reader is told to run again.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Any, NamedTuple

from gungye_wiki.adapters.moved_mark import refuse_moved
from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.cache._paths import NO_WRITING
from gungye_wiki.adapters.system.file_lock import take_lock
from gungye_wiki.adapters.system.open_files import deletes_open_files, refusal_may_pass
from gungye_wiki.adapters.vcs.inside import refuse_kb_link
from gungye_wiki.domain.faults import ChangedMeanwhile


class _Held(NamedTuple):
    shared: bool
    files: tuple[tuple[IO[Any], Path], ...]


_HELD = threading.local()
_LOOKS, _PAUSE = 20, 0.01  # seconds. A folder is gone sooner than that
_CLOSED: set[Path] = set()  # the KBs whose folder refused this process a write in every look


def _held() -> dict[Path, _Held]:
    return _HELD.__dict__.setdefault("paths", {})


def _is_there(handle: IO[Any], path: Path) -> bool:
    """Whether the open file is the one at this path."""
    if not deletes_open_files():
        return True
    try:
        return os.path.samestat(os.fstat(handle.fileno()), os.stat(path))
    except FileNotFoundError:
        return False


def refuse_lost_lock(home: Path) -> None:
    """Before a write counts: ChangedMeanwhile where another command may hold the lock of this KB too, since its file was deleted."""
    held = _held().get(home / ".state" / "dumps.lock")
    if held and not all(_is_there(handle, path) for handle, path in held.files):
        raise ChangedMeanwhile(f"the folder {home / '.state'} was deleted while this ran, as git clean does; nothing was written, run this again")


def _opened(home: Path, path: Path, turn_path: Path) -> tuple[IO[Any], IO[Any]]:
    """The two files of the lock, the turn first, made where they are missing. FileNotFoundError: the folder was deleted just now."""
    path.parent.mkdir(parents=True, exist_ok=True)
    refuse_kb_link(home, ".state")
    if path.is_symlink() or turn_path.is_symlink() or is_link(path.parent / "dumps-journal"):
        raise ValueError(f"{path.parent} is a link or holds one; delete it, it is made again")
    turn = turn_path.open("a+b")
    try:
        return turn, path.open("a+b")
    except OSError:
        turn.close()
        raise


def _opened_when_settled(home: Path, path: Path, turn_path: Path, shared: bool) -> tuple[IO[Any], IO[Any]]:
    """While a folder is being deleted, Windows opens nothing in it and says that it lies elsewhere. So a refusal counts when it stays;
    elsewhere a missing right is one at once. A command asks for the lock many times: where a refusal stayed once, a reader does not wait
    for it again, as it can go without the lock."""
    looks = 0
    while True:
        try:
            files = _opened(home, path, turn_path)
            _CLOSED.discard(home)
            return files
        except FileNotFoundError:
            continue
        except (PermissionError, FileExistsError, ValueError) as exc:
            looks += 1
            no_right = isinstance(exc, OSError) and exc.errno in NO_WRITING
            if looks == _LOOKS or no_right and (not refusal_may_pass() or shared and home in _CLOSED):
                if no_right:
                    _CLOSED.add(home)
                raise
            time.sleep(_PAUSE)


def _opened_to_read(home: Path, path: Path, turn_path: Path) -> tuple[IO[Any], IO[Any]] | None:
    """The two files as they are, locked for a reader. None: they are not there, or cannot be locked."""
    refuse_kb_link(home, ".state")
    files: list[IO[Any]] = []
    try:
        for at in (turn_path, path):
            if at.is_symlink():
                raise ValueError(f"{at.parent} holds a link; delete it, it is made again")
            files.append(at.open("rb"))
        for file in files:
            take_lock(file, shared=True)
        return files[0], files[1]
    except BaseException as exc:
        for file in files:
            file.close()
        if isinstance(exc, OSError):
            return None
        raise


def _as_it_is(home: Path) -> list[tuple[str, int, int]]:
    """What a write changes: every file of the rows, the settings, and a write that waits."""
    found = [home / "kb.toml", home / ".state" / "dumps-journal" / "COMMIT"]
    for folder, _, names in os.walk(home / "dumps"):
        found += [Path(folder) / name for name in names]
    return sorted((str(at), now.st_size, now.st_mtime_ns) for at in found if at.is_file() and (now := at.stat()))


@contextmanager
def _reading_only(home: Path, path: Path, turn_path: Path) -> Iterator[bool]:
    """`state_lock` for a reader of a folder that it may not write to."""
    held = _held()
    if locked := _opened_to_read(home, path, turn_path):
        turn, handle = locked
        turn.close()
        with handle:
            held[path] = _Held(True, ((handle, path),))
            try:
                yield True
            finally:
                del held[path]
        return
    before = _as_it_is(home)
    held[path] = _Held(True, ())
    try:
        yield True
    finally:
        del held[path]
    if _as_it_is(home) != before:
        raise ChangedMeanwhile(f"somebody wrote into {home} while this read it, and without the right to write there no lock keeps them off; run this again")


@contextmanager
def state_lock(home: Path, *, shared: bool = False) -> Iterator[bool]:
    """Hold the lock of the KB in `home`; yields whether this call took it. Reentrant per thread.

    Who holds it shared cannot take it alone in the same thread: two that do so wait for each other for ever.
    Reading needs no right to write into the folder; PermissionError says of a write that it does.
    A folder that the wiki was moved out of can be read and takes no write: MovedAway."""
    path, turn_path = home / ".state" / "dumps.lock", home / ".state" / "dumps.turn"
    held = _held()
    if path in held:
        if held[path].shared and not shared:
            raise RuntimeError(f"{path} is held for reading only; a write takes it before it reads")
        yield False
        return
    if not shared:
        refuse_moved(home)
    while True:
        try:
            turn, handle = _opened_when_settled(home, path, turn_path, shared)
        except OSError as exc:
            if exc.errno not in NO_WRITING:
                raise
            if not shared:
                raise PermissionError(f"{home} is read-only for you, so nothing was written there: it can be asked, but a change, or finishing a write that "
                                      "was stopped, needs the right to write into this folder") from exc
            break
        with turn, handle:  # closing a handle releases its lock
            take_lock(turn, shared)
            take_lock(handle, shared)
            files = ((turn, turn_path), (handle, path))
            if not all(_is_there(file, at) for file, at in files):
                continue
            if shared:
                turn.close()
            held[path] = _Held(shared, files[1:] if shared else files)
            try:
                yield True
            finally:
                del held[path]
            return
    with _reading_only(home, path, turn_path) as taken:
        yield taken
