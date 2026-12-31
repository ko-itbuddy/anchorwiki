"""Whether the folder of a source is on this computer is asked once, before any kind of evidence looks into it.

An adapter that finds no file says "gone". With the whole folder away that is wrong: a drive that is not connected
deletes nothing. A new kind of evidence is asked the same way without a word of its own; one that keeps its originals
elsewhere says `reads_folder = False`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from gungye_wiki.adapters.fs import is_closed, is_empty, is_here
from gungye_wiki.adapters.vcs import git_facts
from gungye_wiki.domain.model import Anchor, Drift, DriftStatus, Locator, Source
from gungye_wiki.domain.not_seen import FOLDER_AWAY, FOLDER_CLOSED, FOLDER_EMPTY


class FolderFirst:
    """An adapter behind that question; every other part of it is its own."""

    def __init__(self, adapter: Any) -> None:
        self._adapter = adapter

    def __getattr__(self, name: str) -> Any:
        if name == "_adapter":  # not there yet, while a copy is made
            raise AttributeError(name)
        return getattr(self._adapter, name)

    def state(self, src: Source) -> str | None:
        """None: not known, so nothing that was found out is kept for the next time."""
        tell = getattr(self._adapter, "state", None)
        return tell(src) if tell and not _why_not_read(src) else None

    def is_current(self, src: Source, loc: Locator, gye: Anchor) -> Drift:
        """The folder is looked at once for all evidence of a command, and again before "gone" is believed:
        it may have been taken away meanwhile."""
        why = git_facts.once(("folder", src.location), lambda: _why_not_read(src))
        found = None if why else self._adapter.is_current(src, loc, gye)
        if found is not None and found.status == DriftStatus.GONE:
            why = _why_not_read(src)
        return Drift(status=DriftStatus.UNCHECKED, detail=f"{src.name}: {why}") if why or found is None else found


def _why_not_read(src: Source) -> str:
    """Asked about a source that something was read from: an empty folder is not what it was read from."""
    if src.location.startswith(("http://", "https://")):
        return ""
    place = Path(src.location)
    if not is_here(place):
        return FOLDER_CLOSED if is_closed(place) else FOLDER_AWAY
    return FOLDER_EMPTY if is_empty(place) else ""


def folder_first(adapter: Any) -> Any:
    return FolderFirst(adapter) if getattr(adapter, "reads_folder", True) else adapter
