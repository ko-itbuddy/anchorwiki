"""The CLI's terminal and stdin adapter."""

from __future__ import annotations

import sys
from typing import TextIO

from gungye_wiki.adapters.cli_prompt import answer_line, is_terminal
from gungye_wiki.domain.cli_contract import CommandIO


def somebody_there() -> bool:
    return is_terminal(sys.stdin)


def somebody_sees() -> bool:
    return is_terminal(sys.stdout)


def answered(prompt: str, *, wanted: str = "y", file: TextIO | None = None, mode: CommandIO | None = None) -> str:
    return answer_line(prompt, wanted=wanted, output=file, mode=mode)
