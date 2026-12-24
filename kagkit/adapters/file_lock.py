"""Locks that the operating system takes back when a program ends, however it ends."""

from __future__ import annotations

import os
from typing import IO, Any


def try_lock(handle: IO[Any]) -> bool:
    """Takes the lock of an open file, or says at once that another program has it. Closing the file gives it back."""
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True
