"""Decisions shared by terminal and program callers."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum


class ExitCode(IntEnum):
    OK = 0
    FAILED = 1
    USAGE = 2
    DEPENDENCIES = 3
    NOT_TRUSTED = 4


@dataclass(frozen=True)
class CommandIO:
    stdin_terminal: bool = False
    output_terminal: bool = False
    json: bool = False
    yes: bool = False

    @property
    def interactive(self) -> bool:
        return self.stdin_terminal and self.output_terminal and not (self.json or self.yes)

    @property
    def show_prompt(self) -> bool:
        return not (self.json or self.yes)

    @property
    def read_stdin(self) -> bool:
        return not self.yes and (not self.json or not self.stdin_terminal)


def option_present(args: Sequence[str], flag: str) -> bool:
    """Whether the token occurs before the option terminator."""
    for argument in args:
        if argument == "--":
            break
        if argument == flag:
            return True
    return False
