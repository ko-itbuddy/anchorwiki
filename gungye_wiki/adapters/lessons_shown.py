"""The note of this computer about the lessons that it has shown, in the cache folder of the user."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import replace
from datetime import date
from pathlib import Path

from gungye_wiki.adapters.ai_session import session_here
from gungye_wiki.adapters.cache._paths import default_cache_dir
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.domain.lesson_move import TOLD
from gungye_wiki.domain.lessons_shown import CLEARED, LISTED, Shown, history_cell, read_shown, still_kept, written


def shown_file() -> Path:
    return default_cache_dir() / "lessons" / "shown.tsv"


def _safe_shown_file() -> Path | None:
    file = shown_file()
    try:
        if is_link(file) or is_link(file.parent):
            return None
    except OSError:
        return None
    return file


def _all_shown() -> list[Shown]:
    file = _safe_shown_file()
    if file is None:
        return []
    try:
        return read_shown(file.read_text(encoding="utf-8", errors="replace"))
    except FileNotFoundError:
        return []


def shown_lately(today: date) -> list[Shown]:
    return [one for one in _all_shown() if still_kept(one, today)]


def note_shown(ids: Collection[str], today: date, *, session_id: str | None = None) -> None:
    """Adds shown lessons and takes out what is too old."""
    if not ids:
        return
    file = _safe_shown_file()
    if file is None:
        return
    conversation = session_here() if session_id is None else session_id
    new = [Shown(today.isoformat(), conversation, "", one) for one in dict.fromkeys(ids)]

    def keep(before: str) -> str:
        again = {one.id for one in new if one.id.startswith(LISTED)}
        return written([*(one for one in read_shown(before) if still_kept(one, today) and one.id not in again), *new])

    LocalFS().change_private(str(file), keep)


def claim_shown(ids: Collection[str], today: date, session_id: str, helper: str = "") -> set[str]:
    """Those of `ids` that the conversation, or this helper agent of it, had not noted yet, noted now. Looking and noting are one step, so of two
    hooks one gets each."""
    file = _safe_shown_file()
    if file is None:
        return set(ids)
    claimed: set[str] = set()
    who = (history_cell(session_id), history_cell(helper))

    def keep(before: str) -> str:
        kept = [one for one in read_shown(before) if still_kept(one, today)]
        claimed.update(set(ids) - {one.id for one in kept if (one.conversation, one.agent) == who})
        return written([*kept, *(Shown(today.isoformat(), *who, one) for one in dict.fromkeys(ids) if one in claimed)])

    LocalFS().change_private(str(file), keep)
    return claimed


def clear_session_shown(session_id: str = "") -> None:
    """Lets the given conversation, or the current one if the hook did not name it, be shown its lessons again. Its lines stay: what moving
    lessons counts is in how many conversations each came up. That it was told to move lessons holds too: once is enough."""
    conversation = history_cell(session_id or session_here())
    file = _safe_shown_file()
    if not conversation or file is None or not file.is_file():
        return

    def keep(before: str) -> str:
        after = (replace(one, agent=CLEARED) if one.conversation == conversation and not one.id.startswith(TOLD) else one
                 for one in read_shown(before))
        return written(dict.fromkeys(after))  # one line for each, however often it is cleared

    LocalFS().change_private(str(file), keep)


def reset_shown() -> None:
    """Clears this computer's shown-session history so file lessons can appear again."""
    file = _safe_shown_file()
    if file is not None and file.exists():
        file.unlink()
