"""What only the console of Windows has to be asked."""

from __future__ import annotations

import sys


def is_console(number: int) -> bool:
    """Whether the open file of this number, which says that it is a terminal, is one. Windows counts `NUL` as a
    terminal, so there the console itself is asked."""
    if sys.platform != "win32":
        return True
    import ctypes
    import msvcrt

    mode = ctypes.c_ulong()
    return bool(ctypes.windll.kernel32.GetConsoleMode(ctypes.c_void_p(msvcrt.get_osfhandle(number)), ctypes.byref(mode)))


def output_code_page() -> int:
    """The code page by which a Windows console reads the output of programs; 0 on other systems and without a console."""
    if sys.platform != "win32":
        return 0
    import ctypes

    return int(ctypes.windll.kernel32.GetConsoleOutputCP())
