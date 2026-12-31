"""What the user of this computer said about pushes, in a file of their own settings, never in a KB."""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path

from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.vcs.trust import make_settings_dir, only_mine, settings_dir

_NOT_PUBLIC, _OFF, _ALL = "not-public ", "off ", "off for every knowledge base"


def answers_file() -> Path:
    return settings_dir() / "push-check.txt"


class AnswersOfThisUser:
    """See `PushAnswers`. One line for each answer; `off <ids> <git folder>` for one repository."""

    def _lines(self) -> list[str]:
        file = answers_file()
        try:
            # What others can write to is not the answer of this user.
            return file.read_text(encoding="utf-8").splitlines() if only_mine(file) and only_mine(file.parent) else []
        except (OSError, UnicodeDecodeError):
            return []

    def _set(self, line: str, there: bool, instead: Collection[str] = ()) -> None:
        if not line.isprintable():
            raise ValueError("this has characters that cannot be shown, so it is not kept")
        file = answers_file()
        make_settings_dir()
        if not only_mine(file.parent) or file.exists() and not only_mine(file):
            raise ValueError(f"others can write to {file} or its folder, so your answer would not count: `chmod go-w` both")

        def change(text: str) -> str:
            kept = [x for x in text.splitlines() if x != line and x not in instead]
            return "".join(f"{x}\n" for x in (*kept, *([line] if there else [])))

        LocalFS().change_private(str(file), change)

    def is_not_public(self, address: str) -> bool:
        return _NOT_PUBLIC + address in self._lines()

    def say_not_public(self, address: str) -> None:
        self._set(_NOT_PUBLIC + address, True)

    def is_off(self) -> bool:
        return _ALL in self._lines()

    def _of(self, repository: str) -> list[str]:
        return [x for x in self._lines() if x.startswith(_OFF) and x.split(" ", 2)[2:] == [repository]]

    def off_for(self, repository: str) -> frozenset[str]:
        return frozenset(name for line in self._of(repository) for name in line.split(" ", 2)[1].split(","))

    def set_off(self, off: bool, repository: str = "", kbs: Collection[str] = ()) -> None:
        self._set(f"{_OFF}{','.join(sorted(kbs))} {repository}" if repository else _ALL, off, self._of(repository) if repository else ())
