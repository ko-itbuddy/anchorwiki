"""`kb.db` as the commands keep it beside a wiki. It is built from the files and from the texts that this computer had then, so it is out of
date when the files say something else, and also when a text is here now that it lacks."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any

from kagkit.adapters.store.following import FollowingStore

LACKS_TEXTS = "without texts that are here now"  # said in place of its fingerprint, so that it equals none


class KeptStore(FollowingStore):
    """`missing` gives the ids of the passages that have no text on this computer."""

    def __init__(self, db_path: str, folder: Callable[[], Path | None], missing: Callable[[], Collection[str]]) -> None:
        super().__init__(db_path, folder)
        self._missing = missing

    def fingerprint(self) -> str | None:
        built = super().fingerprint()
        lacks = set() if built is None else self._lacks()
        return LACKS_TEXTS if lacks and not lacks <= set(self._missing()) else built

    def _lacks(self) -> set[str]:
        from kagkit.adapters.store.models import MODELS

        chunk: Any = MODELS["chunk"]
        try:
            return {key for (key,) in self.pairs(chunk.select(chunk.chunk_id).where(chunk.text.is_null()))}
        except sqlite3.Error:  # built by a program with other tables: its fingerprint says so
            return set()
