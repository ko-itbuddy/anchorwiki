from __future__ import annotations

import ast
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

from kagkit.adapters.cache.kept_copies import KeptCopies
from kagkit.adapters.cache.roblox_asset_cache import RobloxAssetCache
from kagkit.adapters.cache.unity_asset_cache import UnityAssetCache
from kagkit.adapters.cache.view_cache import FolderViewCache
from kagkit.adapters.call_graph.roblox_assets import HEADER_LANGUAGE, XML_LANGUAGE
from kagkit.adapters.codec import document_cache
from kagkit.adapters.codec.document_cache import DocumentCache
from kagkit.adapters.evidence.code_adapter import CodeEvidenceAdapter
from kagkit.adapters.evidence.doc_adapter import DocEvidenceAdapter, DocLinesAdapter
from kagkit.adapters.evidence.law_adapter import LawEvidenceAdapter
from kagkit.adapters.evidence.paper_adapter import PaperEvidenceAdapter
from kagkit.adapters.evidence.web_adapter import WebEvidenceAdapter
from kagkit.adapters.route_map.commit_tree import CommitSourceTree
from kagkit.adapters.route_map.source_tree import LocalSourceTree
from kagkit.adapters.vcs.git_vcs import GitVersionControl
from kagkit.domain.model import Locator, Source
from kagkit.domain.pieces import Piece

ROOT = Path(__file__).resolve().parents[1]
ASSET = ("model", "Assets/model.asset", "local", "stamp")
PIECE: Piece = {
    "chunk_id": "note", "source": "docs", "locator_json": '{"doc_id":"note.md"}',
    "anchor_json": "{}", "text": "example", "parent_id": None,
}


class CacheDietTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_only_remote_documents_admit_excerpts(self) -> None:
        (self.root / "note.md").write_text("Example document", encoding="utf-8")
        for adapter, data in (
            (DocEvidenceAdapter(), {"doc_id": "note.md"}),
            (DocLinesAdapter(), {"doc_id": "note.md"}),
            (CodeEvidenceAdapter(), {"path": "script.py"}),
            (LawEvidenceAdapter(), {"file": "act.md"}),
            (PaperEvidenceAdapter(), {"doi": "10.1000/example"}),
            (WebEvidenceAdapter(), {"snapshot": "page.txt"}),
        ):
            with self.subTest(adapter=type(adapter).__name__):
                src = Source("manual", adapter.kind, str(self.root))
                self.assertFalse(adapter.cache_policy(src, Locator(adapter.kind, data)).allowed)
        remote = DocEvidenceAdapter(revision_port=Mock())
        src = Source("manual", "doc", str(self.root))
        policy = remote.cache_policy(src, Locator("doc", {"doc_id": "guide.md"}))
        self.assertTrue(policy.allowed)
        self.assertEqual(policy.key, "manual:doc:guide.md")
        self.assertFalse(remote.cache_policy(src, Locator("doc", {"doc_id": ".env"})).allowed)

    def test_lazy_reading_opens_only_for_excerpts_and_reuses_context(self) -> None:
        from kagkit.adapters.cache.lazy_cache import LazySourceCache

        events: list[str] = []

        @contextmanager
        def reading() -> Iterator[None]:
            events.append("enter")
            try:
                yield
            finally:
                events.append("exit")

        storage = Mock(get=Mock(return_value=None), put=Mock(return_value=(True, "ok")))
        storage.reading.side_effect = reading
        factory = Mock(return_value=storage)
        cache = LazySourceCache(factory)
        with cache.reading(), cache.reading():
            pass
        factory.assert_not_called()
        with cache.reading():
            with cache.reading():
                self.assertIsNone(cache.get("doc", "note.md"))
            self.assertEqual(events, ["enter"])
            self.assertEqual(cache.put("doc", "note.md", "part", {}, full_text="full"), (True, "ok"))
        storage.put.assert_called_once_with("doc", "note.md", "part", {}, full_text="full")
        factory.assert_called_once_with()
        self.assertEqual(events, ["enter", "exit"])
        with self.assertRaises(ValueError), cache.reading():
            cache.put("doc", "note.md", "part", {})
            raise ValueError("read interrupted")
        self.assertEqual(events, ["enter", "exit", "enter", "exit"])

    def test_local_asset_sizes_and_kinds(self) -> None:
        roblox = Mock(spec=RobloxAssetCache)
        unity = Mock(spec=UnityAssetCache)
        roblox.get.return_value = unity.get.return_value = None
        tree = LocalSourceTree(roblox, unity)
        for name, language, size in (
            ("model.rbxl", HEADER_LANGUAGE, 80 * 1024),
            ("model.rbxmx", XML_LANGUAGE, 64 * 1024 - 1),
            ("model.rbxmx", XML_LANGUAGE, 1_000_001),
            ("model.asset", "unity", 64 * 1024 - 1),
            ("model.asset.META", "unity", 80 * 1024),
        ):
            with self.subTest(name=name, size=size):
                path = self.root / name
                path.write_bytes(b"x" * size)
                self.assertEqual(tree._read_local(path, name, language, None)[1], "")
        self.assertEqual(roblox.mock_calls, [])
        self.assertEqual(unity.mock_calls, [])
        for name, language, cache in (("model.rbxmx", XML_LANGUAGE, roblox), ("model.asset", "unity", unity)):
            path = self.root / name
            path.write_bytes(b"x" * (64 * 1024))
            self.assertEqual(tree._read_local(path, name, language, None)[1], "")
            cache.get.assert_called_once()
            cache.put.assert_called_once()

    def test_commit_assets_bypass_small_unity_and_pointers(self) -> None:
        vcs = Mock(spec=GitVersionControl)
        roblox = Mock(spec=RobloxAssetCache)
        unity = Mock(spec=UnityAssetCache)
        tree = CommitSourceTree(vcs, {}, roblox, unity)
        src = Source("game", "code", str(self.root))
        for name, mode, is_unity, data in (
            ("model.rbxl", "120000", False, b"../.git/annex/objects/aa/bb/object"),
            ("model.asset", "120000", True, b"../.git/annex/objects/aa/bb/object"),
            ("model.asset.META", "100644", True, b"fileFormatVersion: 2\n"),
            ("model.asset", "100644", True, b"x" * (16 * 1024 - 1)),
        ):
            with self.subTest(name=name, mode=mode):
                vcs.stream_blob.return_value = io.BytesIO(data)
                vcs.map_blob_size.return_value = len(data)
                self.assertEqual(tree._asset(src, name, (mode, "object"), unity=is_unity)[1], "")
        vcs.map_blob_size.assert_called_once_with(src, "object")
        self.assertEqual(roblox.mock_calls, [])
        self.assertEqual(unity.mock_calls, [])
        unity.get.return_value = "cached unity"
        vcs.map_blob_size.return_value = 16 * 1024
        self.assertEqual(tree._asset(src, "model.asset", ("100644", "object"), unity=True), ("cached unity", ""))
        vcs.map_blob_size.side_effect = RuntimeError("blob is unavailable")
        self.assertEqual(tree._asset(src, "model.asset", ("100644", "object"), unity=True), ("cached unity", ""))
        roblox.get.return_value = "cached roblox"
        self.assertEqual(tree._asset(src, "model.rbxl", ("100644", "object")), ("cached roblox", ""))

    def test_asset_stats_and_purge_include_old_buckets(self) -> None:
        base = self.root / "cache"
        for cache in (RobloxAssetCache(base), UnityAssetCache(base)):
            with self.subTest(folder=cache.folder.name):
                self.assertEqual(cache.stats(), {"entries": 0, "bytes": 0})
                self.assertEqual(cache.purge(), 0)
                cache.put(ASSET, "example")
                (cache.folder / "abc").write_bytes(b"old")
                (cache.folder / "other").write_bytes(b"unrelated")
                current = next(cache.folder.glob("*.z"))
                self.assertEqual(cache.stats(), {"entries": 2, "bytes": current.stat().st_size + 3})
                self.assertEqual(cache.purge(), 2)
                self.assertEqual(cache.stats(), {"entries": 0, "bytes": 0})
                self.assertTrue((cache.folder / "other").is_file())

    def test_asset_purge_skips_links_and_kept_copies_clear_assets(self) -> None:
        base = self.root / "cache"
        roblox, unity = RobloxAssetCache(base), UnityAssetCache(base)
        for cache in (roblox, unity):
            cache.put(ASSET, "example")
        outside = self.root / "outside"
        outside.write_bytes(b"keep me")
        linked = roblox.folder / ("a" * 64 + ".z")
        try:
            linked.symlink_to(outside)
        except (NotImplementedError, OSError):
            self.skipTest("symbolic links are unavailable")
        self.assertEqual(roblox.stats()["entries"], 1)
        with patch("kagkit.adapters.cache.kept_copies.remove_left", return_value=True):
            _, left = KeptCopies(base, self.root / "wiki").clear("current")
        self.assertEqual(left, [])
        self.assertEqual(roblox.stats()["entries"], 0)
        self.assertEqual(unity.stats()["entries"], 0)
        self.assertTrue(linked.is_symlink())
        self.assertEqual(outside.read_bytes(), b"keep me")

    def _document_folder(self, base: Path) -> Path:
        view = FolderViewCache(base / "views", self.root / "wiki", self.root / "work")
        rows = view.rows_folder()
        assert rows is not None
        rows.mkdir(mode=0o700)
        return rows / "documents"

    def test_document_mtime_budget_and_owned_cache_maintenance(self) -> None:
        base = self.root / "cache"
        folder = self._document_folder(base)
        cache = DocumentCache(folder, "policy")
        cache.pieces("old", "one", "docs", "note.md", [PIECE])
        old = next(folder.iterdir())
        size = old.stat().st_size
        os.utime(old, (1, 1))
        with patch.object(document_cache, "_CACHE_BYTES", size + 3):
            cache.pieces("new", "one", "docs", "note.md", [PIECE])
        self.assertIsNone(cache.pieces("old", "one", "docs", "note.md"))
        self.assertEqual(cache.pieces("new", "one", "docs", "note.md"), [PIECE])
        views = base / "views"
        unowned = views / "stray" / ".rows" / "documents"
        unowned.mkdir(parents=True)
        (unowned / old.name).write_bytes(b"keep me")
        self.assertEqual(document_cache.document_cache_stats(views), {"entries": 1, "bytes": size})
        self.assertEqual(document_cache.purge_document_caches(views), 1)
        self.assertEqual(document_cache.document_cache_stats(views), {"entries": 0, "bytes": 0})
        self.assertTrue((unowned / old.name).is_file())

    def test_cache_cli_counts_assets_and_documents(self) -> None:
        base = self.root / "cache"
        folder = self._document_folder(base)
        DocumentCache(folder, "policy").pieces("example", "one", "docs", "note.md", [PIECE])
        documents = {"entries": 1, "bytes": next(folder.iterdir()).stat().st_size}
        assets = {}
        for name, cache in (("roblox", RobloxAssetCache(base)), ("unity", UnityAssetCache(base))):
            cache.put(ASSET, "example")
            assets[name] = {"entries": 1, "bytes": next(cache.folder.glob("*.z")).stat().st_size}
        env = {**os.environ, "KAG_CACHE_DIR": str(base)}
        cmd = [sys.executable, str(ROOT / "scripts/cache.py")]
        stats = subprocess.run([*cmd, "stats"], env=env, cwd=self.root, capture_output=True, text=True, check=True)
        data = json.loads(stats.stdout)
        self.assertEqual(data["assets"], assets)
        self.assertEqual(data["documents"], documents)
        purge = subprocess.run([*cmd, "purge"], env=env, cwd=self.root, capture_output=True, text=True, check=True)
        self.assertIn("removed=3;", purge.stdout)
        self.assertEqual(list(folder.iterdir()), [])
        for cache in (RobloxAssetCache(base), UnityAssetCache(base)):
            self.assertEqual(list(cache.folder.iterdir()), [])

    def test_view_keep_reads_source_once_and_hashes_the_copy(self) -> None:
        work = self.root / "work"
        work.mkdir()
        (self.root / "wiki").mkdir()
        source = work / "answer"
        body = b"answer\n" * 50_000
        source.write_bytes(body)
        cache = FolderViewCache(self.root / "cache" / "views", self.root / "wiki", work)
        real_open = Path.open
        reads: list[Path] = []

        def track_open(path: Path, *args, **kwargs):
            if path == source:
                reads.append(path)
            return real_open(path, *args, **kwargs)

        with patch.object(Path, "open", track_open):
            cache.keep("key", {"ready": True})
        stored = cache.kept / "key"
        self.assertEqual(reads, [source])
        self.assertEqual((stored / source.name).read_bytes(), body)
        note = json.loads((stored / "view.json").read_text(encoding="utf-8"))
        self.assertEqual(note["files"], {source.name: hashlib.sha256(body).hexdigest()})
        self.assertEqual(cache.restore("key", lambda _: True), {"ready": True})
        (stored / source.name).write_bytes(b"changed")
        self.assertIsNone(cache.restore("key", lambda _: True))

    def test_store_and_cache_import_boundaries(self) -> None:
        adapters = ROOT / "kagkit" / "adapters"
        for path, forbidden, top_only in (
            ("cache/view_cache.py", "kagkit.adapters.store", True),
            ("store/living.py", "kagkit.adapters.cache", False),
        ):
            with self.subTest(path=path):
                tree = ast.parse((adapters / path).read_text(encoding="utf-8"))
                for node in tree.body if top_only else ast.walk(tree):
                    if isinstance(node, ast.Import):
                        names = [alias.name for alias in node.names]
                    elif isinstance(node, ast.ImportFrom):
                        names = [node.module or ""]
                    else:
                        continue
                    self.assertFalse(any(name == forbidden or name.startswith(forbidden + ".") for name in names))
