"""What the user of this computer said about pushes, in a file of their own settings, never in a KB."""

from __future__ import annotations

from pathlib import Path

from kagkit.adapters.fs import LocalFS
from kagkit.adapters.vcs.trust import only_mine, settings_dir

_NOT_PUBLIC, _OFF, _ALL = "not-public ", "off ", "for every knowledge base"


def answers_file() -> Path:
    return settings_dir() / "push-check.txt"


class AnswersOfThisUser:
    """See `PushAnswers`. One line for each answer."""

    def _has(self, line: str) -> bool:
        file = answers_file()
        try:
            # What others can write to is not the answer of this user.
            return only_mine(file) and only_mine(file.parent) and line in file.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            return False

    def _set(self, line: str, there: bool) -> None:
        if not line.isprintable():
            raise ValueError("this has characters that cannot be shown, so it is not kept")

        def change(text: str) -> str:
            kept = [x for x in text.splitlines() if x != line]
            return "".join(f"{x}\n" for x in (*kept, *([line] if there else [])))

        LocalFS().change_private(str(answers_file()), change)

    def is_not_public(self, address: str) -> bool:
        return self._has(_NOT_PUBLIC + address)

    def say_not_public(self, address: str) -> None:
        self._set(_NOT_PUBLIC + address, True)

    def is_off(self, repository: str = "") -> bool:
        return self._has(_OFF + (repository or _ALL))

    def set_off(self, off: bool, repository: str = "") -> None:
        if off != self.is_off(repository):
            self._set(_OFF + (repository or _ALL), off)
