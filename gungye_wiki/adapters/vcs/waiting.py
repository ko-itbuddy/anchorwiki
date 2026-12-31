"""Which folders of this computer wait for the user's yes, so that `gye trust` can ask about them one after the other.

A session writes this list when a command is refused, so nothing in it is believed: a line only says where to look. What is asked
about is read from the folder again, and only a yes of the user writes to the list of what is accepted."""

from __future__ import annotations

import os
from collections.abc import Collection
from pathlib import Path

from gungye_wiki.adapters.vcs.trust import add_to_own, settings_dir

_MOST, _LONGEST = 100, 1000


def waiting_file() -> Path:
    return settings_dir() / "waiting-for-trust.txt"


def _plain(line: str) -> bool:
    """A full path that can be shown as it is: no control sign, not endless."""
    return 0 < len(line) <= _LONGEST and line.isprintable() and os.path.isabs(line)


def waiting() -> list[Path]:
    """The folders on the list, each once; what is no plain full path is left out. Empty where there is no list."""
    try:
        with waiting_file().open("rb") as file:
            text = file.read(_MOST * _LONGEST).decode("utf-8", "replace")
    except OSError:
        return []
    lines = (line.removesuffix("\r") for line in text.split("\n"))  # written as text, a line ends in "\r\n" on Windows
    return [Path(line) for line in dict.fromkeys(lines) if _plain(line)][:_MOST]


def note_waiting(folder: Path) -> None:
    """Remember a folder whose command was refused. Where that cannot be written, the refusal stands all the same."""
    line = str(folder)
    there = waiting()
    if not _plain(line) or Path(line) in there or len(there) >= _MOST:
        return
    try:
        add_to_own(waiting_file(), f"{line}\n")
    except OSError:
        pass


def note_refusal(exc: BaseException) -> None:
    """`note_waiting` for the folder that a refusal says to ask about, if it says one."""
    if folder := getattr(exc, "waits", ""):
        note_waiting(Path(folder))


def no_longer_waiting(folders: Collection[Path]) -> None:
    """Takes folders off the list. Not locked, on purpose: a folder noted while this writes can be lost, and its next refused command
    notes it again. A list that cannot be written stays as it is, and the yes that was given holds."""
    kept = [folder for folder in waiting() if folder not in folders]
    file = waiting_file()
    if not file.exists():
        return
    part = file.with_name(f"{file.name}.{os.getpid()}.part")  # two that run at once do not share one
    try:
        part.unlink(missing_ok=True)
        add_to_own(part, "".join(f"{folder}\n" for folder in kept))
        os.replace(part, file)
    except OSError:
        pass
