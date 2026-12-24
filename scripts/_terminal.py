"""Whether a person can answer at the standard input."""

from __future__ import annotations

import os
import sys


def somebody_there() -> bool:
    """False for a file, a pipe and the null device. Windows counts `NUL` as a terminal, so there the console itself is asked."""
    if sys.stdin is None or sys.stdin.closed or not sys.stdin.isatty():  # None: started without any input, as a service may be
        return False
    if os.name != "nt":
        return True
    try:
        number = sys.stdin.fileno()
    except (OSError, ValueError):  # no file of the system stands behind it
        return True
    import ctypes
    import msvcrt

    mode = ctypes.c_ulong()
    return bool(ctypes.windll.kernel32.GetConsoleMode(ctypes.c_void_p(msvcrt.get_osfhandle(number)), ctypes.byref(mode)))
