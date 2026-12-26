"""Whether a person can answer at the standard input and sees the standard output."""

from __future__ import annotations

import sys
from typing import TextIO

from kagkit.adapters.system.console import is_console


def somebody_there() -> bool:
    return _is_terminal(sys.stdin)


def somebody_sees() -> bool:
    return _is_terminal(sys.stdout)


def _is_terminal(stream: TextIO | None) -> bool:
    """False for a file, a pipe and the null device."""
    if stream is None or stream.closed or not stream.isatty():  # None: started without it, as a service may be
        return False
    try:
        number = stream.fileno()
    except (OSError, ValueError):  # no file of the system stands behind it
        return True
    return is_console(number)
