"""The lock of one KB: many may read its dumps at once, a write is alone.

The system gives a lock back when its process ends, however it ends, so a cut-off command blocks nobody.
It keeps no order among those that wait: readers that follow each other without a gap would hold off a write for ever.
So everyone goes through `dumps.turn` first. A write keeps it until it is done, and no new reader gets past it.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from kagkit.adapters.file_lock import take_lock
from kagkit.adapters.vcs.inside import refuse_kb_link

_HELD = threading.local()


@contextmanager
def state_lock(home: Path, *, shared: bool = False) -> Iterator[bool]:
    """Hold the lock of the KB in `home`; yields whether this call took it. Reentrant per thread.

    Who holds it shared cannot take it alone in the same thread: two that do so wait for each other for ever.
    """
    path, turn_path = home / ".state" / "dumps.lock", home / ".state" / "dumps.turn"
    held: dict[Path, bool] = _HELD.__dict__.setdefault("paths", {})
    if path in held:
        if held[path] and not shared:
            raise RuntimeError(f"{path} is held for reading only; a write takes it before it reads")
        yield False
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    refuse_kb_link(home, ".state")
    if path.is_symlink() or turn_path.is_symlink() or (path.parent / "dumps-journal").is_symlink():
        raise ValueError(f"{path.parent} is a link or holds one; delete it, it is made again")
    with turn_path.open("a+b") as turn, path.open("a+b") as handle:  # closing a handle releases its lock
        take_lock(turn, shared)
        take_lock(handle, shared)
        if shared:
            turn.close()
        held[path] = shared
        try:
            yield True
        finally:
            del held[path]
