"""Terminal and stdin handling for CLI commands."""

from __future__ import annotations

import sys
from typing import TextIO

from gungye_wiki.adapters.system.console import is_console
from gungye_wiki.domain.cli_contract import CommandIO


def is_terminal(stream: TextIO | None) -> bool:
    if stream is None or stream.closed or not stream.isatty():
        return False
    try:
        number = stream.fileno()
    except (OSError, ValueError):
        return True
    return is_console(number)


def current_io(*, output: TextIO | None = None, as_json: bool = False, yes: bool = False) -> CommandIO:
    return CommandIO(is_terminal(sys.stdin), is_terminal(sys.stdout if output is None else output), as_json, yes)


def _line() -> str | None:
    """An empty line at EOF and None if the bytes could not be decoded."""
    if sys.stdin is None:
        return ""
    try:
        binary = getattr(sys.stdin, "buffer", None)
        line = sys.stdin.readline() if binary is None else binary.readline().decode(sys.stdin.encoding or "utf-8")
    except UnicodeError:
        return None
    return None if any(c == "\ufffd" or "\ud800" <= c <= "\udfff" for c in line) else line


def answer_line(prompt: str, *, wanted: str = "y", output: TextIO | None = None, mode: CommandIO | None = None) -> str:
    mode = current_io(output=output) if mode is None else mode
    if mode.yes and wanted == "y":
        return "y"
    if not mode.read_stdin:
        return ""
    while True:
        if mode.show_prompt:
            print(prompt, end="", flush=True, file=output)
        line = _line()
        if line is not None and (line.isascii() or not wanted.isascii()):
            return line.strip()
        if not mode.show_prompt:
            return ""
        print("\nNot understood, and nothing was answered by it: switch your input method to English and type again.\n"
              "알아듣지 못했습니다. 한/영 키를 눌러 영문으로 바꾸고 다시 입력하세요.", file=output)
