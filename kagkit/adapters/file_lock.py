"""Locks that the operating system takes back when a program ends, however it ends."""

from __future__ import annotations

import errno
import os
from typing import IO, Any

_TAKEN = {errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES, *([errno.EDEADLK] if os.name == "nt" else [])}


def try_lock(handle: IO[Any]) -> bool:
    """Takes the lock of an open file, or says at once that another program has it. Closing the file gives it back.

    A disk that has no locks raises OSError: nobody may take that for a lock of somebody else.
    """
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno in _TAKEN:
            return False
        raise
    return True
