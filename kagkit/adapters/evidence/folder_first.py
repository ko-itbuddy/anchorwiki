"""Whether the folder of a source is on this computer is asked once, before any kind of evidence looks into it.

An adapter that finds no file says "gone". With the whole folder away that is wrong: a drive that is not connected
deletes nothing. A new kind of evidence is asked the same way without a word of its own; one that keeps its originals
elsewhere says `reads_folder = False`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from kagkit.adapters.fs import is_closed, is_here
from kagkit.domain.model import Anchor, Drift, DriftStatus, Locator, Source
from kagkit.domain.not_seen import FOLDER_AWAY, FOLDER_CLOSED


class FolderFirst:
    """An adapter behind that question; every other part of it is its own."""

    def __init__(self, adapter: Any) -> None:
        self._adapter = adapter

    def __getattr__(self, name: str) -> Any:
        if name == "_adapter":  # not there yet, while a copy is made
            raise AttributeError(name)
        return getattr(self._adapter, name)

    def is_current(self, src: Source, loc: Locator, anc: Anchor) -> Drift:
        if not src.location.startswith(("http://", "https://")) and not is_here(Path(src.location)):
            why = FOLDER_CLOSED if is_closed(Path(src.location)) else FOLDER_AWAY
            return Drift(status=DriftStatus.UNCHECKED, detail=f"{src.name}: {why}")
        return self._adapter.is_current(src, loc, anc)


def folder_first(adapter: Any) -> Any:
    return FolderFirst(adapter) if getattr(adapter, "reads_folder", True) else adapter
