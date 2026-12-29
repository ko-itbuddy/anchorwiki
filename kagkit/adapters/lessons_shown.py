"""The note of this computer about the lessons that it has shown, in the cache folder of the user."""

from __future__ import annotations

import os
from collections.abc import Collection
from datetime import date
from pathlib import Path

from kagkit.adapters.ai_session import session_here
from kagkit.adapters.cache._paths import default_cache_dir
from kagkit.adapters.peers import replace_file
from kagkit.domain.lessons_shown import Shown, first_day, read_shown, written


def shown_file() -> Path:
    return default_cache_dir() / "lessons" / "shown.tsv"


def _all_shown() -> list[Shown]:
    try:
        return read_shown(shown_file().read_text(encoding="utf-8", errors="replace"))
    except FileNotFoundError:
        return []


def shown_lately(today: date) -> list[Shown]:
    return [one for one in _all_shown() if one.day >= first_day(today)]


def note_shown(ids: Collection[str], today: date) -> None:
    """Adds them, and takes out what is too old. A line that another program adds in that moment may be lost: then a lesson is shown twice."""
    if not ids:
        return
    file, before = shown_file(), _all_shown()
    new = [Shown(today.isoformat(), session_here(), "", one) for one in dict.fromkeys(ids)]
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if len(kept := shown_lately(today)) < len(before):
        replace_file(file, written([*kept, *new]), mode=0o600)
        return
    with os.fdopen(os.open(file, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a", encoding="utf-8", newline="\n") as out:
        out.write(written(new))


def reset_shown() -> None:
    """Clears this computer's shown-session history so file lessons can appear again."""
    file = shown_file()
    if file.exists():
        file.unlink()
