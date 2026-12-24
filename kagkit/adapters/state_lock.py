"""The lock of one KB: many may read its dumps at once, a write is alone.

The system gives a lock back when its process ends, however it ends, so a cut-off command blocks nobody.
It keeps no order among those that wait: readers that follow each other without a gap would hold off a write for ever.
So everyone goes through `dumps.turn` first. A write keeps it until it is done, and no new reader gets past it.

`git clean` deletes the folder of the lock while somebody holds it, and the next command locks a new file. So whoever got a lock looks
whether the file is still at its path, and a write looks once more before it counts (`refuse_lost_lock`).
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Any, NamedTuple

from kagkit.adapters.file_lock import take_lock
from kagkit.adapters.vcs.inside import refuse_kb_link
from kagkit.domain.faults import ChangedMeanwhile


class _Held(NamedTuple):
    shared: bool
    files: tuple[tuple[IO[Any], Path], ...]


_HELD = threading.local()
_LOOKS, _PAUSE = 20, 0.01  # seconds. A folder is gone sooner than that


def _held() -> dict[Path, _Held]:
    return _HELD.__dict__.setdefault("paths", {})


def _is_there(handle: IO[Any], path: Path) -> bool:
    """Whether the open file is the one at this path. Windows deletes no file that is open."""
    if os.name == "nt":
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
    if path.is_symlink() or turn_path.is_symlink() or (path.parent / "dumps-journal").is_symlink():
        raise ValueError(f"{path.parent} is a link or holds one; delete it, it is made again")
    turn = turn_path.open("a+b")
    try:
        return turn, path.open("a+b")
    except OSError:
        turn.close()
        raise


def _opened_when_settled(home: Path, path: Path, turn_path: Path) -> tuple[IO[Any], IO[Any]]:
    """While a folder is being deleted, Windows opens nothing in it and says that it lies elsewhere. So a refusal counts when it stays."""
    looks = 0
    while True:
        try:
            return _opened(home, path, turn_path)
        except FileNotFoundError:
            continue
        except (PermissionError, FileExistsError, ValueError):
            looks += 1
            if looks == _LOOKS:
                raise
            time.sleep(_PAUSE)


@contextmanager
def state_lock(home: Path, *, shared: bool = False) -> Iterator[bool]:
    """Hold the lock of the KB in `home`; yields whether this call took it. Reentrant per thread.

    Who holds it shared cannot take it alone in the same thread: two that do so wait for each other for ever.
    """
    path, turn_path = home / ".state" / "dumps.lock", home / ".state" / "dumps.turn"
    held = _held()
    if path in held:
        if held[path].shared and not shared:
            raise RuntimeError(f"{path} is held for reading only; a write takes it before it reads")
        yield False
        return
    while True:
        turn, handle = _opened_when_settled(home, path, turn_path)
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
