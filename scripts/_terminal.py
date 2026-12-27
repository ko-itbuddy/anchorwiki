"""Whether a person can answer at the standard input and sees the standard output, and what that person types."""

from __future__ import annotations

import sys
from typing import TextIO

from kagkit.adapters.system.console import is_console


def somebody_there() -> bool:
    return _is_terminal(sys.stdin)


def somebody_sees() -> bool:
    return _is_terminal(sys.stdout)


def answered(prompt: str, *, wanted: str = "y", file: TextIO | None = None) -> str:
    """The line that a person types, without the blank around it; "" for Enter alone and at the end of input, which is a no.

    A line that cannot be read is no answer: it says so and asks again. That is one whose bytes are no text, as an input method that
    composes letters can leave behind, and one with letters that `wanted` cannot have, such as a Hangul letter on the y key."""
    while True:
        print(prompt, end="", flush=True, file=file)
        line = _line()
        if line is not None and (line.isascii() or not wanted.isascii()):
            return line.strip()
        print("\nNot understood, and nothing was answered by it: switch your input method to English and type again.\n"
              "알아듣지 못했습니다. 한/영 키를 눌러 영문으로 바꾸고 다시 입력하세요.", file=file)


def _line() -> str | None:
    """The next line of the standard input, "" at its end; None when its bytes are no text."""
    if sys.stdin is None:
        return ""
    try:
        # Line by line from the bytes: one that is no text does not take the lines behind it along.
        if (binary := getattr(sys.stdin, "buffer", None)) is None:
            line = sys.stdin.readline()
        else:
            line = binary.readline().decode(sys.stdin.encoding or "utf-8")
    except UnicodeError:
        return None
    return None if any(c == "\ufffd" or "\ud800" <= c <= "\udfff" for c in line) else line


def _is_terminal(stream: TextIO | None) -> bool:
    """False for a file, a pipe and the null device."""
    if stream is None or stream.closed or not stream.isatty():  # None: started without it, as a service may be
        return False
    try:
        number = stream.fileno()
    except (OSError, ValueError):  # no file of the system stands behind it
        return True
    return is_console(number)
