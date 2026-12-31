"""The lock of an open file. The system takes it back when the file is closed or its program ends, however it ends.

A disk that has no locks raises OSError: nobody may take that for a lock of somebody else.
"""

from __future__ import annotations

import errno
import sys
from typing import Any

from gungye_wiki.domain.steps import step

if sys.platform == "win32":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    class _Overlapped(ctypes.Structure):
        """Says from where in the file on: all zero is its first byte."""

        _fields_ = [
            ("Internal", ctypes.c_void_p), ("InternalHigh", ctypes.c_void_p),
            ("Offset", wintypes.DWORD), ("OffsetHigh", wintypes.DWORD), ("hEvent", wintypes.HANDLE),
        ]

    _AT_ONCE, _ALONE = 1, 2  # LOCKFILE_FAIL_IMMEDIATELY, LOCKFILE_EXCLUSIVE_LOCK; without the first the call waits
    _TAKEN = 33  # ERROR_LOCK_VIOLATION
    _lock_file_ex = ctypes.WinDLL("kernel32", use_last_error=True).LockFileEx
    _lock_file_ex.argtypes = (
        wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(_Overlapped),
    )
    _lock_file_ex.restype = wintypes.BOOL

    def _lock(handle: Any, shared: bool, wait: bool) -> bool:
        # `msvcrt.locking` knows no lock that several hold at once.
        how = (0 if shared else _ALONE) | (0 if wait else _AT_ONCE)
        if _lock_file_ex(msvcrt.get_osfhandle(handle.fileno()), how, 0, 1, 0, ctypes.byref(_Overlapped())):
            return True
        error = ctypes.get_last_error()
        if error == _TAKEN and not wait:
            return False
        raise ctypes.WinError(error)
else:
    import fcntl

    def _lock(handle: Any, shared: bool, wait: bool) -> bool:
        try:
            fcntl.flock(handle.fileno(), (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | (0 if wait else fcntl.LOCK_NB))
        except OSError as exc:
            if not wait and exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES):
                return False
            raise
        return True


def take_lock(handle: Any, shared: bool = False) -> None:
    """Waits for the lock. Several can hold it `shared` at once, or one alone."""
    with step("lock"):
        _lock(handle, shared, wait=True)


def try_lock(handle: Any, shared: bool = False) -> bool:
    """Takes the lock, or says at once that another program has it."""
    return _lock(handle, shared, wait=False)
