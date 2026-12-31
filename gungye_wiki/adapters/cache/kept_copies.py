"""Texts of a knowledge base that this computer keeps beside it: the kept answers and the excerpts."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import tempfile
from pathlib import Path

from gungye_wiki.adapters.cache.former_files import clear_former_files
from gungye_wiki.adapters.cache.kept_facts import KeptFacts
from gungye_wiki.adapters.cache.passing_folder import remove_left
from gungye_wiki.adapters.cache.roblox_asset_cache import RobloxAssetCache
from gungye_wiki.adapters.cache.unity_asset_cache import UnityAssetCache
from gungye_wiki.adapters.cache.view_cache import FolderViewCache

ANSWERS, EXCERPTS, PASSING = "the kept answers", "the kept excerpts", "a temporary folder"
ASSETS = "the kept asset projections"


class KeptCopies:
    """Remembers for which state of the KB the copies were last cleared, so that the same state keeps them.

    Without such a note (an older version, a new computer) nobody knows what they hold, and they are cleared.
    """

    def __init__(self, base: Path, kb_dir: Path) -> None:
        self.base, self.kb_dir = base, kb_dir.resolve()
        self._views = FolderViewCache(base / "views", self.kb_dir, self.kb_dir)
        self._note = base / "cleared" / self._views.kept.name

    def cleared_for(self, state: str) -> bool:
        try:
            return self._note.read_text(encoding="utf-8") == _digest(state)
        except (OSError, UnicodeError):
            return False

    def clear(self, state: str, rows: str | None = None, building: bool = False) -> tuple[list[str], list[str]]:
        """(what held something and is empty now, what could not be cleared). Only a whole success is remembered.

        `rows`: the state of the database that belongs to `state`; a living database that holds only this one stays.
        `building`: a build follows, and its own clearing is the one that counts."""
        done, left = [], []
        had = self._views.kept.exists()
        if not (self._views.forget(rows, building) and KeptFacts(self.base).forget(self.kb_dir)):
            left.append(ANSWERS)
        elif had:
            done.append(ANSWERS)
        try:
            # One file for all KBs of the user; what another one loses is read again from its originals.
            if (self.base / "cache-2.db").exists():
                from gungye_wiki.adapters.cache.sqlite_cache import SqliteSourceCache  # it loads Peewee

                if SqliteSourceCache(self.base).purge():
                    done.append(EXCERPTS)
        except (OSError, sqlite3.Error):
            left.append(EXCERPTS)
        assets = (RobloxAssetCache(self.base), UnityAssetCache(self.base))
        results = [cache.clear() for cache in assets]
        if any(removed for removed, _ in results):
            done.append(ASSETS)
        if not all(ok for _, ok in results):
            left.append(ASSETS)
        if not remove_left():
            left.append(PASSING)
        if not left and not building:
            self._remember(state)
        return done, left

    def clear_former(self) -> list[str]:
        """The files that 0.8.3 keeps of this wiki, for a command that says that a text is gone. Returns what may still hold one."""
        return [f"the file {path} of version 0.8.3" for path in clear_former_files(self.base, self._views.rows_folder_of_all())]

    def _remember(self, state: str) -> None:
        """A failure only means that the next command clears once more."""
        try:
            self._note.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            handle, fresh = tempfile.mkstemp(prefix="new-", dir=self._note.parent)
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                out.write(_digest(state))
            os.replace(fresh, self._note)
        except OSError:
            pass


def _digest(state: str) -> str:
    return hashlib.sha256(state.encode("utf-8")).hexdigest()
