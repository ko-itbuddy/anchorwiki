"""Whether a person can answer at the standard input and sees the standard output."""

from __future__ import annotations

import os
import sys
from typing import TextIO


def somebody_there() -> bool:
    return _is_terminal(sys.stdin)


def somebody_sees() -> bool:
    return _is_terminal(sys.stdout)


def _is_terminal(stream: TextIO | None) -> bool:
    """False for a file, a pipe and the null device. Windows counts `NUL` as a terminal, so there the console itself is asked."""
    if stream is None or stream.closed or not stream.isatty():  # None: started without it, as a service may be
        return False
    if os.name != "nt":
        return True
    try:
        number = stream.fileno()
    except (OSError, ValueError):  # no file of the system stands behind it
        return True
    import ctypes
    import msvcrt

    mode = ctypes.c_ulong()
    return bool(ctypes.windll.kernel32.GetConsoleMode(ctypes.c_void_p(msvcrt.get_osfhandle(number)), ctypes.byref(mode)))
