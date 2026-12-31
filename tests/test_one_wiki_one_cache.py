"""A folder has one name in the cache, however its path is written, and clearing leaves no copy of it."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.cache._paths import as_on_disk, kept_name
from gungye_wiki.adapters.cache.kept_copies import ANSWERS, KeptCopies
from gungye_wiki.adapters.cache.kept_facts import KeptFacts
from gungye_wiki.adapters.cache.reading_cache import FolderReadings
from gungye_wiki.adapters.cache.view_cache import FolderViewCache
from gungye_wiki.domain.telling import Facts


class OneWikiOneCache(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.kb = self.top / "wiki" / "kb"
        self.kb.mkdir(parents=True)
        self.base = self.top / "home" / "cache"

    def other_spelling(self) -> Path:
        other = self.top / "WIKI" / "KB"
        if not other.is_dir():
            self.skipTest("this disk tells large letters from small ones")
        return other

    def test_every_cache_names_a_folder_by_one_function(self) -> None:
        name = hashlib.sha256(str(self.kb).encode()).hexdigest()[:32]
        self.assertEqual(kept_name(self.kb), name)
        self.assertEqual({FolderViewCache(self.base / "views", self.kb, self.top).kept.name, FolderReadings(self.base / "readings", self.kb).kept.name,
                          KeptFacts(self.base)._place(self.kb).name}, {name})

    def test_two_spellings_are_one_folder(self) -> None:
        other = self.other_spelling()
        self.assertEqual((as_on_disk(other), kept_name(other)), (self.kb, kept_name(self.kb)))

    def test_a_folder_that_is_not_there_keeps_its_path(self) -> None:
        self.assertEqual(as_on_disk(self.top / "Gone" / "kb"), self.top / "Gone" / "kb")

    def test_clearing_takes_every_copy_away(self) -> None:
        other = self.other_spelling()
        work = self.top / "work"
        work.mkdir()
        (work / "view.txt").write_text("ZEBRAWORD", encoding="utf-8")
        FolderViewCache(self.base / "views", other, work).keep("state", {})
        KeptFacts(self.base).put(other, "content", Facts({"a": "ZEBRAWORD"}, ()))
        # as a program leaves it that named the folder by the path as it was typed
        typed = self.base / "views" / hashlib.sha256(str(other).encode()).hexdigest()[:32]
        (typed / "state").mkdir(parents=True, mode=0o700)
        (typed / "kb.path").write_text(str(other), encoding="utf-8")
        (typed / "state" / "view.txt").write_text("ZEBRAWORD", encoding="utf-8")
        away = self.base / "views" / "of-another-wiki"
        away.mkdir()
        (away / "kb.path").write_text(str(self.top), encoding="utf-8")
        done, left = KeptCopies(self.base, self.kb).clear("state")
        self.assertEqual((ANSWERS in done, left), (True, []))
        self.assertEqual([p for p in self.base.rglob("*") if p.is_file() and b"ZEBRAWORD" in p.read_bytes()], [])
        self.assertTrue(away.is_dir())


if __name__ == "__main__":
    unittest.main()
