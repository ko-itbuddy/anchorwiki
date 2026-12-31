"""Inspect and prune saved views without a selected wiki."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest import mock

from gungye_wiki.adapters.cache.view_cache import FolderViewCache
from scripts import cache
from tests.test_peers import run


class ViewCacheTest(unittest.TestCase):
    def test_prune_lists_and_removes_only_the_orphan(self) -> None:
        top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        base = top / "cache" / "views"
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(base.parent)))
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
        self.assertIn(f"orphan view: {json.dumps(str(gone), ensure_ascii=False)}", self.run_cache("prune").splitlines())
        self.assertTrue((copies[0] / "current" / "test.txt").is_file())
        self.assertFalse(copies[1].exists())

    def test_global_prune_ignores_broken_default_kb_and_keeps_existing_owners(self) -> None:
        top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        base = top / "cache" / "views"
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(base.parent)))
        self.enterContext(chdir(top))
        default, empty, no_config, gone = (top / name for name in ("kb", "empty", "no-config", "gone"))
        for path in (default, empty, no_config, gone):
            path.mkdir()
        (default / "kb.toml").write_text("[broken", encoding="utf-8")
        (no_config / "notes.txt").touch()
        work = top / "work"
        work.mkdir()
        views = [FolderViewCache(base, kb, work) for kb in (empty, no_config, gone)]
        for view in views:
            view.keep("current", {})
        gone.rmdir()
        with mock.patch.object(cache, "load_kb_context", wraps=cache.load_kb_context) as load:
            self.assertIn(f"orphan view: {json.dumps(str(gone), ensure_ascii=False)}", self.run_cache("prune").splitlines())
            load.assert_not_called()
        self.assertTrue(all(view.kept.is_dir() for view in views[:2]))
        self.assertFalse(views[-1].kept.exists())

    def test_stats_show_last_restore_and_fall_back_for_older_views(self) -> None:
        top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        base = top / "cache" / "views"
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(base.parent)))
        work = top / "work"
        work.mkdir()
        (work / "test.txt").write_text("view content", encoding="utf-8")
        kb = top / "kb"
        kb.mkdir()
        view = FolderViewCache(base, kb, work, now=mock.Mock(side_effect=[100, 200]))
        view.keep("current", {"key": "value"})

        def last_used() -> float:
            return float(json.loads(self.run_cache("stats"))["views"]["entries"][0]["mtime"])

        self.assertEqual(last_used(), 100)
        (view.kept / "last_used").unlink()
        self.assertEqual(last_used(), view.kept.stat().st_mtime)
        (work / "test.txt").unlink()
        self.assertEqual(view.restore("current", lambda _: True), {"key": "value"})
        self.assertEqual(last_used(), 200)

    def run_cache(self, action: str) -> str:
        code, out, *errors = run(cache, action)
        self.assertEqual(code, 0, (out, errors))
        return out
