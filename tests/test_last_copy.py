"""How long the database of a wiki stays whose folder is not here: it may hold the only copy of the texts."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from gungye_wiki.adapters.cache import view_cache  # noqa: E402


class LastCopyTest(unittest.TestCase):
    """The database of a wiki whose folder is not here."""

    DAY = 24 * 3600

    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.now = 1_800_000_000.0
        self.enterContext(mock.patch.object(view_cache, "program_id", return_value="p"))
        self.away = self.cache("away")
        self.rows = self.away.rows_folder() or self.fail("no place")
        self.rows.mkdir()
        (self.rows / "rows-2.db").write_bytes(b"texts")
        os.utime(self.rows / "rows-2.db", (self.now, self.now))
        self.made = self.away.kept / "view1"
        self.made.mkdir()

    def cache(self, name: str) -> view_cache.FolderViewCache:
        kb, work = self.home / name, self.home / f"work-{name}"
        kb.mkdir()
        work.mkdir()
        return view_cache.FolderViewCache(self.home / "cache" / "views", kb, work, lambda: self.now)

    def another_command(self) -> None:
        if not hasattr(self, "here"):
            self.here = self.cache("here")
        self.here.keep("k", {})

    def test_the_database_of_a_wiki_that_is_away_stays_for_thirty_days(self) -> None:
        self.away.kb_dir.rmdir()
        self.another_command()
        self.assertEqual((self.rows.is_dir(), self.made.exists()), (True, False))
        self.now += 30 * self.DAY
        self.another_command()
        self.assertEqual((self.rows / "rows-2.db").read_bytes(), b"texts")
        self.now += 1
        self.another_command()
        self.assertFalse(self.away.kept.exists())

    def test_a_wiki_that_is_here_keeps_all(self) -> None:
        self.now += 99 * self.DAY
        self.another_command()
        self.assertEqual((self.rows.is_dir(), self.made.is_dir()), (True, True))

    def test_text_that_must_be_nowhere_goes_at_once(self) -> None:
        self.assertTrue(self.away.forget())
        self.assertFalse(self.away.kept.exists())

    def test_what_has_no_database_goes_at_once(self) -> None:
        (self.rows / "rows-2.db").unlink()
        self.away.kb_dir.rmdir()
        self.another_command()
        self.assertFalse(self.away.kept.exists())


if __name__ == "__main__":
    unittest.main()
