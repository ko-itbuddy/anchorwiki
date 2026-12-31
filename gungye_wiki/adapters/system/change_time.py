"""When a file was changed last, its content or its times: a time that a program does not put back by the way.

`st_ctime_ns` is that time, but on Windows it is the time when the file was made.
"""

from __future__ import annotations

import os
from pathlib import Path

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    class _BasicInfo(ctypes.Structure):
        """FILE_BASIC_INFO: times in steps of 100 ns since the year 1601."""

        _fields_ = [
            ("CreationTime", ctypes.c_int64), ("LastAccessTime", ctypes.c_int64), ("LastWriteTime", ctypes.c_int64),
            ("ChangeTime", ctypes.c_int64), ("FileAttributes", wintypes.DWORD),
        ]

    _ATTRIBUTES_ONLY = 0x80  # FILE_READ_ATTRIBUTES
    _SHARED = 1 | 2 | 4  # with who reads, writes, renames or deletes it: a look stands in nobody's way
    _EXISTING = 3  # OPEN_EXISTING
    _THE_LINK_ITSELF = 0x200000  # FILE_FLAG_OPEN_REPARSE_POINT
    _NO_HANDLE = ctypes.c_void_p(-1).value  # INVALID_HANDLE_VALUE
    _UNTIL_1970 = 116_444_736_000_000_000
    _kernel = getattr(ctypes, "WinDLL")("kernel32")
    _create_file, _close, _ask = _kernel.CreateFileW, _kernel.CloseHandle, _kernel.GetFileInformationByHandleEx
    _create_file.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    )
    _create_file.restype = wintypes.HANDLE
    _close.argtypes = (wintypes.HANDLE,)
    _ask.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)

    def changed_ns(path: Path, seen: os.stat_result) -> int:
        """`seen` is what `lstat` said of the file. 0 where the disk does not tell, as FAT and some network drives: then nobody
        may take the file for unchanged."""
        handle = _create_file(str(path), _ATTRIBUTES_ONLY, _SHARED, None, _EXISTING, _THE_LINK_ITSELF, None)
        if handle in (None, _NO_HANDLE):
            return 0
        try:
            told = _BasicInfo()
            if not _ask(handle, 0, ctypes.byref(told), ctypes.sizeof(told)) or told.ChangeTime <= 0:
                return 0
            return max(0, (told.ChangeTime - _UNTIL_1970) * 100)
        finally:
            _close(handle)
else:
    def changed_ns(path: Path, seen: os.stat_result) -> int:
        """`seen` is what `lstat` said of the file. 0 where the disk does not tell: then nobody may take the file for unchanged."""
        return seen.st_ctime_ns
