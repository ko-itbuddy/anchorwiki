"""Inspect and prune saved views without a selected wiki."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kagkit.adapters.cache.view_cache import FolderViewCache
from scripts import cache
from tests.test_peers import run


class ViewCacheTest(unittest.TestCase):
    def test_prune_lists_and_removes_only_the_orphan(self) -> None:
        top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        base = top / "cache" / "views"
        self.enterContext(mock.patch.dict(os.environ, KAG_CACHE_DIR=str(base.parent)))
        work = top / "work"
        work.mkdir()
        (work / "test.txt").write_text("an example view", encoding="utf-8")
        live, gone = top / "live", top / "gone"
        copies = []
        for kb in (live, gone):
            kb.mkdir()
            (kb / "kb.toml").write_text("", encoding="utf-8")
            view = FolderViewCache(base, kb, work)
            view.keep("current", {})
            copies.append(view.kept)

        before = json.loads(self.run_cache("stats"))
        entries = before["views"]["entries"]
        self.assertEqual(before["views"]["count"], 2)
        self.assertEqual({entry["kb_path"] for entry in entries}, {str(live), str(gone)})
        self.assertGreater(before["views"]["bytes"], 0)
        self.assertEqual(before["views"]["bytes"], sum(entry["bytes"] for entry in entries))
        self.assertTrue(all(entry["mtime"] > 0 for entry in entries))

        (gone / "kb.toml").unlink()
        gone.rmdir()
        self.assertIn(str(gone), self.run_cache("prune"))
        self.assertTrue((copies[0] / "current" / "test.txt").is_file())
        self.assertFalse(copies[1].exists())

    def run_cache(self, action: str) -> str:
        code, out, *errors = run(cache, action)
        self.assertEqual(code, 0, (out, errors))
        return out
