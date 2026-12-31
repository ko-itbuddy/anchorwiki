"""Check which source data is cached and when cache reads and cleanup happen."""

from __future__ import annotations

import ast
import hashlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable, Iterator
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from gungye_wiki.adapters.cache import view_cache
from gungye_wiki.adapters.cache.kept_copies import ASSETS, KeptCopies
from gungye_wiki.adapters.cache.lazy_cache import LazySourceCache
from gungye_wiki.adapters.cache.null_cache import NullCache
from gungye_wiki.adapters.cache.roblox_asset_cache import RobloxAssetCache
from gungye_wiki.adapters.cache.unity_asset_cache import UnityAssetCache
from gungye_wiki.adapters.cache.view_cache import FolderViewCache
from gungye_wiki.adapters.call_graph.roblox_assets import HEADER_LANGUAGE, XML_LANGUAGE
from gungye_wiki.adapters.clock import SystemClock
from gungye_wiki.adapters.codec import document_cache
from gungye_wiki.adapters.codec.document_cache import DocumentCache
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter
from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter, DocLinesAdapter
from gungye_wiki.adapters.evidence.law_adapter import LawEvidenceAdapter
from gungye_wiki.adapters.evidence.paper_adapter import PaperEvidenceAdapter
from gungye_wiki.adapters.evidence.web_adapter import WebEvidenceAdapter
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.route_map.commit_tree import CommitSourceTree
from gungye_wiki.adapters.route_map.source_tree import LocalSourceTree
from gungye_wiki.adapters.store.sqlite_store import SqliteStore
from gungye_wiki.adapters.system.file_lock import try_lock
from gungye_wiki.adapters.system.owner import files_have_owners
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl
from gungye_wiki.application.fetch_uc import STAMP_REL
from gungye_wiki.application.query_uc import execute_query
from gungye_wiki.domain.logical_form import PlanStep, QueryPlan
from gungye_wiki.domain.model import Locator, Source
from gungye_wiki.domain.pieces import Piece
from scripts import _wiring
from scripts.cache import main as cache_main
from tests.living_codec import WikiCodec
from tests.rows_contract import evidence, source
from tests.test_leads import small_kb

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

    def test_local_unity_cache_uses_the_asset_revision_after_reading(self) -> None:
        unity = Mock(spec=UnityAssetCache)
        unity.get.return_value = None
        tree = LocalSourceTree(unity_cache=unity)
        path = self.root / "model.asset"
        path.write_bytes(b"x" * (64 * 1024))
        before = path.stat()
        fields = list(before)
        fields[stat.ST_ATIME] += 1

        for modified_ns in (before.st_mtime_ns, before.st_mtime_ns + 1):
            with self.subTest(content_changed=modified_ns != before.st_mtime_ns):
                unity.reset_mock()
                after = os.stat_result(fields, {
                    "st_atime_ns": before.st_atime_ns + 1_000_000_000,
                    "st_mtime_ns": modified_ns,
                    "st_ctime_ns": before.st_ctime_ns,
                })
                with patch("gungye_wiki.adapters.route_map.source_tree.os.fstat", side_effect=[before, after]):
                    self.assertEqual(tree._read_local(path, path.name, "unity", None)[1], "")
                unity.get.assert_called_once()
                if modified_ns == before.st_mtime_ns:
                    unity.put.assert_called_once()
                else:
                    unity.put.assert_not_called()

    def test_lazy_prune_operations_start_and_share_reading(self) -> None:
        for first in ("last_pruned", "prune", "mark_pruned"):
            with self.subTest(first=first):
                events: list[str] = []

                @contextmanager
                def reading() -> Iterator[None]:
                    events.append("enter")
                    yield
                    events.append("exit")

                storage = Mock()
                storage.reading.side_effect = reading
                storage.last_pruned.return_value = "stamp"
                storage.prune.return_value = 2
                cache = LazySourceCache(Mock(return_value=storage))
                servable = Mock()
                operations: dict[str, tuple[Callable[[], object], object]] = {
                    "last_pruned": (cache.last_pruned, "stamp"),
                    "prune": (lambda: cache.prune(servable), 2),
                    "mark_pruned": (lambda: cache.mark_pruned("stamp"), None),
                }
                with cache.reading():
                    for name in (first, *(name for name in operations if name != first)):
                        method, expected = operations[name]
                        self.assertEqual(method(), expected)
                        self.assertEqual(events, ["enter"])
                storage.last_pruned.assert_called_once_with()
                storage.prune.assert_called_once_with(servable)
                storage.mark_pruned.assert_called_once_with("stamp")
                self.assertEqual(events, ["enter", "exit"])

    def _query_with_document(self, docs: DocEvidenceAdapter, cache: LazySourceCache) -> str:
        fs, clock = LocalFS(), SystemClock()
        stamp = clock.now().isoformat()
        fs.write_json(str(self.root / STAMP_REL), {"app": stamp, "docs": stamp})
        for name in ("note.md", "guide.md"):
            (self.root / name).write_text("Example document.\n", encoding="utf-8")
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        rows = small_kb([("rule.example", "Example", "An example document")])
        rows.set_table("source", [
            {**source("app"), "location": str(self.root)},
            {**source("docs"), "kind": "doc", "location": str(self.root)},
        ])
        src = Source("docs", "doc", str(self.root))
        for seq, name in enumerate(("note.md", "guide.md"), 1):
            loc = Locator("doc", {"doc_id": name})
            rows.upsert("evidence", {
                **evidence("node:rule.example"), "seq": seq, "kind": "doc", "source": "docs",
                "locator_json": loc.to_json(), "anchor_json": docs.anchor(src, loc).to_json(),
            })
        store = SqliteStore(str(self.root / "index.sqlite"))
        store.rebuild(rows, pack, "stamp", discard=True)
        plan = QueryPlan("example", (
            PlanStep("Seed", {"text": "example"}, "nodes"),
            PlanStep("Source", {"var": "nodes"}, "sources"),
            PlanStep("Output", {"vars": ["sources"]}, "out"),
        ))
        result = execute_query(
            fs=fs, codec=WikiCodec(), store=store, clock=clock, pack=pack, decisions={},
            evidence_adapters={"code": CodeEvidenceAdapter(), "doc": docs}, cache=cache,
            kb_dir=str(self.root), dump_dir=str(self.root), plan=plan, check_store_fresh=False,
        )
        self.assertTrue(result.ok, result.errors)
        self.assertEqual([item["text"].strip() for item in result.bundle["sources"]["items"]], ["Example document."] * 2)
        return stamp

    def test_local_query_with_fetch_stamp_never_opens_excerpt_cache(self) -> None:
        factory = Mock()
        self._query_with_document(DocEvidenceAdapter(), LazySourceCache(factory))
        factory.assert_not_called()

    def test_cache_or_none_falls_back_to_null_cache_once_when_open_fails(self) -> None:
        self.assertIsInstance(_wiring.cache_or_none("null"), NullCache)
        self.assertIsNone(_wiring.cache_or_none("unknown"))
        with patch.object(_wiring, "make_cache", side_effect=OSError("cache unavailable")) as make:
            cache = _wiring.cache_or_none("sqlite-cache")
            make.assert_not_called()
            self._query_with_document(DocEvidenceAdapter(), cache)
            make.assert_not_called()
            revision = Mock(current_revision=Mock(return_value="r1"), fetch_doc=Mock(return_value="Example document.\n"))
            self._query_with_document(DocEvidenceAdapter(revision_port=revision), cache)
            make.assert_called_once_with("sqlite-cache")

    def test_remote_query_prunes_once_inside_excerpt_reading(self) -> None:
        storage = Mock()

        @contextmanager
        def reading() -> Iterator[None]:
            storage.enter()
            try:
                yield
            finally:
                storage.exit()

        storage.reading.side_effect = reading
        storage.last_pruned.return_value = "2020-01-01T00:00:00+00:00"
        storage.prune.return_value = 0
        storage.get.return_value = None
        factory = Mock(return_value=storage)
        revision = Mock(current_revision=Mock(return_value="r1"), fetch_doc=Mock(return_value="Example document.\n"))
        stamp = self._query_with_document(DocEvidenceAdapter(revision_port=revision), LazySourceCache(factory))
        factory.assert_called_once_with()
        storage.mark_pruned.assert_called_once_with(stamp)
        self.assertEqual([entry[0] for entry in storage.mock_calls], [
            "reading", "enter", "last_pruned", "prune", "mark_pruned", "get", "put", "get", "put", "exit",
        ])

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
        with patch("gungye_wiki.adapters.cache.kept_copies.remove_left", return_value=True):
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

    def _asset_purge_cli(self, base: Path) -> tuple[int, str, str]:
        output, errors = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {"GUNGYE_WIKI_CACHE_DIR": str(base)}), redirect_stdout(output), redirect_stderr(errors):
            code = cache_main(["purge", "--kb", str(self.root / "wiki")])
        return code, output.getvalue(), errors.getvalue()

    def test_asset_clear_reports_linked_lock(self) -> None:
        base = self.root / "cache"
        caches = (RobloxAssetCache(base), UnityAssetCache(base))
        for cache in caches:
            cache.put(ASSET, "example")
        lock = base / "roblox-assets.lock"
        lock.unlink()
        outside = self.root / "outside"
        outside.write_text("keep", encoding="utf-8")
        try:
            lock.symlink_to(outside)
        except (NotImplementedError, OSError):
            self.skipTest("symbolic links are unavailable")
        for cache in caches:
            self.assertEqual(cache.clear(), (0, False))
        kept = KeptCopies(base, self.root / "wiki")
        with patch("gungye_wiki.adapters.cache.kept_copies.remove_left", return_value=True):
            self.assertEqual(kept.clear("stamp"), ([], [ASSETS]))
        self.assertFalse(kept.cleared_for("stamp"))
        code, _, errors = self._asset_purge_cli(base)
        self.assertEqual(code, 1)
        self.assertIn("FAIL cache purge removed=0", errors)
        self.assertIn(ASSETS, errors)
        self.assertEqual(outside.read_text(encoding="utf-8"), "keep")
        self.assertTrue(lock.is_symlink())
        for cache in caches:
            self.assertEqual(cache.get(ASSET), "example")

    def test_asset_clear_reports_partial_unlink_failure(self) -> None:
        base = self.root / "cache"
        caches = (RobloxAssetCache(base), UnityAssetCache(base))
        blocked = set()
        for cache in caches:
            cache.put(ASSET, "example")
            blocked.add(next(cache.folder.glob("*.z")))
        real_unlink = Path.unlink

        def refuse(path: Path, missing_ok: bool = False) -> None:
            if path in blocked:
                raise PermissionError(path)
            real_unlink(path, missing_ok=missing_ok)

        with patch.object(Path, "unlink", refuse):
            for cache in caches:
                (cache.folder / "abc").write_bytes(b"old")
                self.assertEqual(cache.clear(), (1, False))
                (cache.folder / "abc").write_bytes(b"old")
            kept = KeptCopies(base, self.root / "wiki")
            with patch("gungye_wiki.adapters.cache.kept_copies.remove_left", return_value=True):
                self.assertEqual(kept.clear("stamp"), ([ASSETS], [ASSETS]))
            self.assertFalse(kept.cleared_for("stamp"))
            for cache in caches:
                (cache.folder / "abc").write_bytes(b"old")
            code, _, errors = self._asset_purge_cli(base)
            self.assertEqual(code, 1)
            self.assertIn("FAIL cache purge removed=2", errors)
            self.assertIn(ASSETS, errors)
        for cache in caches:
            self.assertEqual(cache.get(ASSET), "example")
            self.assertFalse((cache.folder / "abc").exists())

    def _assert_inaccessible_assets(self, base: Path) -> None:
        for cache in (RobloxAssetCache(base), UnityAssetCache(base)):
            self.assertEqual(cache.clear(), (0, False))
        kept = KeptCopies(base, self.root / "wiki")
        with patch("gungye_wiki.adapters.cache.kept_copies.remove_left", return_value=True):
            self.assertEqual(kept.clear("stamp"), ([], [ASSETS]))
        self.assertFalse(kept.cleared_for("stamp"))
        code, _, errors = self._asset_purge_cli(base)
        self.assertEqual(code, 1)
        self.assertIn(ASSETS, errors)

    @unittest.skipUnless(os.name == "posix", "POSIX paths are required")
    def test_asset_clear_reports_folder_lstat_failure(self) -> None:
        base = self.root / "cache"
        caches = (RobloxAssetCache(base), UnityAssetCache(base))
        for cache in caches:
            cache.put(ASSET, "example")
        blocked = {cache.folder for cache in caches}
        real_lstat = Path.lstat

        def refuse(path: Path) -> os.stat_result:
            if path in blocked:
                raise PermissionError(path)
            return real_lstat(path)

        with patch.object(Path, "lstat", refuse):
            self._assert_inaccessible_assets(base)
        for cache in caches:
            self.assertEqual(cache.get(ASSET), "example")

    @unittest.skipUnless(files_have_owners(), "POSIX modes are required")
    def test_asset_clear_reports_unsearchable_parent(self) -> None:
        if getattr(os, "geteuid", lambda: 0)() == 0:
            self.skipTest("root can search a directory without execute permission")
        parent = self.root / "blocked"
        base = parent / "cache"
        caches = (RobloxAssetCache(base), UnityAssetCache(base))
        for cache in caches:
            cache.put(ASSET, "example")
        parent.chmod(0o600)
        try:
            for cache in caches:
                with self.assertRaises(PermissionError):
                    cache.folder.lstat()
                self.assertEqual(cache.clear(), (0, False))
        finally:
            parent.chmod(0o700)
        for cache in caches:
            self.assertEqual(cache.get(ASSET), "example")

    def test_asset_clear_succeeds_for_empty_and_missing_folders(self) -> None:
        for exists in (False, True):
            with self.subTest(exists=exists):
                base = self.root / str(exists)
                for cache in (RobloxAssetCache(base), UnityAssetCache(base)):
                    if exists:
                        base.mkdir(mode=0o700, exist_ok=True)
                        cache.folder.mkdir(mode=0o700)
                    self.assertEqual(cache.clear(), (0, True))
                kept = KeptCopies(base, self.root / "wiki")
                with patch("gungye_wiki.adapters.cache.kept_copies.remove_left", return_value=True):
                    self.assertEqual(kept.clear("stamp"), ([], []))
                self.assertTrue(kept.cleared_for("stamp"))
                code, output, errors = self._asset_purge_cli(base)
                self.assertEqual((code, errors), (0, ""))
                self.assertIn("ok cache purge removed=0", output)

    @unittest.skipUnless(files_have_owners(), "file ownership and POSIX modes are required")
    def test_document_refuses_group_writable_folders(self) -> None:
        direct = self.root / "documents"
        direct.mkdir()
        direct.chmod(0o775)
        rows = self.root / ".rows"
        nested = rows / "documents"
        nested.mkdir(parents=True, mode=0o700)
        rows.chmod(0o775)
        self._assert_document_refused(direct, direct)
        self._assert_document_refused(nested, nested)

    def test_document_refuses_linked_rows_parent(self) -> None:
        external = self.root / "external" / "documents"
        external.mkdir(parents=True, mode=0o700)
        rows = self.root / ".rows"
        try:
            rows.symlink_to(external.parent, target_is_directory=True)
        except (NotImplementedError, OSError):
            self.skipTest("symbolic links are unavailable")
        self._assert_document_refused(rows / "documents", external)

    def _assert_document_refused(self, access: Path, actual: Path) -> None:
        item = actual / ("a" * 64)
        item.write_bytes(b"example")
        with patch.object(document_cache, "_CACHE_BYTES", 0):
            document_cache._evict_documents(access)
        self.assertEqual(item.read_bytes(), b"example")
        DocumentCache(access, "policy").pieces("new", "one", "docs", "note.md", [PIECE])
        self.assertEqual(list(actual.iterdir()), [item])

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

    @unittest.skipUnless(document_cache._supports_dir_fd(), "directory descriptors are required")
    def test_document_io_uses_pinned_descriptors(self) -> None:
        base = self.root / "cache"
        folder = self._document_folder(base)
        cache = DocumentCache(folder, "policy")
        cache.pieces("old", "one", "docs", "note.md", [PIECE])
        old = next(folder.iterdir())
        size = old.stat().st_size
        os.utime(old, (1, 1))
        name = hashlib.sha256(b"policynew").hexdigest()
        supports = document_cache._supports_dir_fd
        with (
            patch.object(document_cache, "_supports_dir_fd", return_value=supports()),
            patch.object(document_cache, "_CACHE_BYTES", size),
            patch.object(os, "open", wraps=os.open) as opened,
            patch.object(os, "replace", wraps=os.replace) as replaced,
            patch.object(os, "listdir", wraps=os.listdir) as listed,
            patch.object(os, "stat", wraps=os.stat) as stated,
            patch.object(os, "unlink", wraps=os.unlink) as unlinked,
        ):
            cache.pieces("new", "one", "docs", "note.md", [PIECE])
            tmp_call, = (c for c in opened.call_args_list if str(c.args[0]).startswith(".tmp-"))
            dir_fd = tmp_call.kwargs["dir_fd"]
            self.assertIsInstance(dir_fd, int)
            replaced.assert_called_once_with(tmp_call.args[0], name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
            unlinked.assert_called_once_with(old.name, dir_fd=dir_fd)
            listed.assert_any_call(dir_fd)
            stated.assert_any_call(old.name, dir_fd=dir_fd, follow_symlinks=False)

            self.assertEqual(cache.pieces("new", "one", "docs", "note.md"), [PIECE])
            read_call, = (c for c in opened.call_args_list if c.args[0] == name)
            self.assertIsInstance(read_call.kwargs["dir_fd"], int)
            for call in opened.call_args_list:
                if call.args[0] != Path(folder.anchor):
                    self.assertIsInstance(call.kwargs["dir_fd"], int)
                    self.assertEqual(Path(call.args[0]).name, call.args[0])

            views = base / "views"
            stated.reset_mock()
            listed.reset_mock()
            self.assertEqual(document_cache.document_cache_stats(views), {"entries": 1, "bytes": size})
            stat_call, = (c for c in stated.call_args_list if c.args[0] == name)
            self.assertIsInstance(stat_call.kwargs["dir_fd"], int)
            listed.assert_any_call(stat_call.kwargs["dir_fd"])
            self.assertEqual(document_cache.purge_document_caches(views), 1)
            self.assertEqual(unlinked.call_args.args, (name,))
            self.assertIsInstance(unlinked.call_args.kwargs["dir_fd"], int)

    @unittest.skipUnless(document_cache._supports_dir_fd(), "directory descriptors are required")
    @unittest.skipUnless(Path("/proc/self/fd").is_dir(), "descriptor counts require procfs")
    def test_document_io_errors_close_descriptors(self) -> None:
        folder = self._document_folder(self.root / "cache")
        cache = DocumentCache(folder, "policy")
        cache.pieces("old", "one", "docs", "note.md", [PIECE])
        old = next(folder.iterdir())
        real_open = os.open
        before = len(os.listdir("/proc/self/fd"))
        for fail_at in (folder.name, old.name, ".tmp-", "replace"):
            with self.subTest(fail_at=fail_at):
                def open_file(path, *args, **kwargs):
                    if str(path).startswith(fail_at):
                        raise PermissionError(path)
                    return real_open(path, *args, **kwargs)

                replacement = (
                    patch.object(os, "replace", side_effect=PermissionError)
                    if fail_at == "replace" else patch.object(os, "open", open_file)
                )
                with patch.object(document_cache, "_supports_dir_fd", return_value=True), replacement:
                    for _ in range(5):
                        if fail_at in (folder.name, old.name):
                            self.assertIsNone(cache.pieces("old", "one", "docs", "note.md"))
                        else:
                            self.assertIsNone(cache.pieces("new", "one", "docs", "note.md", [PIECE]))
                self.assertEqual(len(os.listdir("/proc/self/fd")), before)
                self.assertEqual(list(folder.iterdir()), [old])
                self.assertEqual(cache.pieces("old", "one", "docs", "note.md"), [PIECE])

    def test_cache_cli_counts_assets_and_documents(self) -> None:
        base = self.root / "cache"
        folder = self._document_folder(base)
        DocumentCache(folder, "policy").pieces("example", "one", "docs", "note.md", [PIECE])
        documents = {"entries": 1, "bytes": next(folder.iterdir()).stat().st_size}
        assets = {}
        for name, cache in (("roblox", RobloxAssetCache(base)), ("unity", UnityAssetCache(base))):
            cache.put(ASSET, "example")
            assets[name] = {"entries": 1, "bytes": next(cache.folder.glob("*.z")).stat().st_size}
        env = {**os.environ, "GUNGYE_WIKI_CACHE_DIR": str(base)}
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
        adapters = ROOT / "gungye_wiki" / "adapters"
        for path, forbidden, top_only in (
            ("cache/view_cache.py", "gungye_wiki.adapters.store", True),
            ("store/living.py", "gungye_wiki.adapters.cache", False),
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

    def test_view_overwrite_recovers_from_copy_and_publish_failures(self) -> None:
        work = self.root / "work"
        work.mkdir()
        wiki = self.root / "wiki"
        wiki.mkdir()
        source = work / "answer"
        cache = FolderViewCache(self.root / "cache" / "views", wiki, work)
        target = cache.kept / "key"
        source.write_text("original", encoding="utf-8")
        cache.keep("key", {"version": "original"}, {"ready": True})
        real_replace = os.replace

        def refuse_publish(src: Path, dst: Path) -> None:
            if dst == target and src.name.startswith("new-"):
                raise OSError("publish failed")
            real_replace(src, dst)

        for failure in (
            patch.object(view_cache, "_copy_with_sha256", side_effect=OSError("copy failed")),
            patch.object(os, "replace", refuse_publish),
        ):
            source.unlink()
            source.write_text("replacement", encoding="utf-8")
            with failure:
                cache.keep("key", {"version": "replacement"})
            self.assertEqual(cache.restore("key", lambda _: True), {"version": "original"})
            self.assertEqual(source.read_text(encoding="utf-8"), "original")
            self.assertEqual(cache.last(), {"ready": True})
            for pattern in ("new-*", "old-*", ".backup-*"):
                self.assertEqual(list(cache.kept.glob(pattern)), [])

    def test_view_backup_survives_failed_publish_and_rollback(self) -> None:
        work = self.root / "work"
        work.mkdir()
        source = work / "answer"
        wiki = self.root / "wiki"
        wiki.mkdir()
        cache = FolderViewCache(self.root / "cache" / "views", wiki, work)
        target = cache.kept / "key"
        backup = cache.kept / ".backup-key"
        source.write_bytes(b"original")
        cache.keep("key", {"version": "original"})
        source.write_bytes(b"replacement")
        real_replace = os.replace

        def refuse_publish_and_rollback(src: Path, dst: Path) -> None:
            if dst == target:
                raise OSError("rename failed")
            real_replace(src, dst)

        with patch.object(os, "replace", refuse_publish_and_rollback):
            cache.keep("key", {"version": "replacement"})
            self.assertFalse(target.exists())
            self.assertTrue(backup.is_dir())
            self.assertEqual(list(cache.kept.glob("new-*")), [])
            self.assertIsNone(cache.last())
            with patch.object(view_cache, "_file_sha256", wraps=view_cache._file_sha256) as digest:
                self.assertEqual(cache.restore("key", lambda _: True), {"version": "original"})
                digest.assert_called_once_with(backup / "answer")

        self.assertEqual(source.read_bytes(), b"original")
        self.assertEqual(cache.restore("key", lambda _: True), {"version": "original"})
        self.assertFalse(backup.exists())

    def test_view_restore_reads_verified_backup_when_lock_is_unavailable(self) -> None:
        work = self.root / "work"
        work.mkdir()
        wiki = self.root / "wiki"
        wiki.mkdir()
        source = work / "answer"
        source.write_bytes(b"original")
        cache = FolderViewCache(self.root / "cache" / "views", wiki, work)
        cache.keep("key", {"version": "original"})
        target = cache.kept / "key"
        backup = cache.kept / ".backup-key"
        os.replace(target, backup)
        with patch.object(view_cache, "take_lock", side_effect=PermissionError):
            self.assertEqual(cache.restore("key", lambda _: True), {"version": "original"})
            self.assertTrue(backup.is_dir())
            self.assertFalse(target.exists())
            (backup / "answer").unlink()
            (backup / "answer").write_bytes(b"corrupted")
            self.assertIsNone(cache.restore("key", lambda _: True))
        self.assertEqual(source.read_bytes(), b"original")

    def test_view_backup_is_refreshed_before_tidy_and_publish(self) -> None:
        work = self.root / "work"
        work.mkdir()
        source = work / "answer"
        now = view_cache._ABANDONED_SECONDS + 10
        wiki = self.root / "wiki"
        wiki.mkdir()
        cache = FolderViewCache(self.root / "cache" / "views", wiki, work, now=lambda: now)
        target = cache.kept / "key"
        backup = cache.kept / ".backup-key"
        source.write_bytes(b"original")
        cache.keep("key", {"version": "original"})
        os.utime(target, (1, 1))
        source.write_bytes(b"replacement")
        real_replace = os.replace

        def tidy_then_refuse(src: Path, dst: Path) -> None:
            if dst == target and src.name.startswith("new-"):
                with (cache.kept / ".view.lock").open("r+b") as handle:
                    self.assertFalse(try_lock(handle))
                self.assertEqual(backup.stat().st_mtime, now)
                cache._tidy("another-key")
                self.assertTrue(backup.is_dir())
                raise OSError("publish failed")
            real_replace(src, dst)

        with patch.object(os, "replace", tidy_then_refuse):
            cache.keep("key", {"version": "replacement"})
        with patch.object(view_cache, "_file_sha256", wraps=view_cache._file_sha256) as digest:
            self.assertEqual(cache.restore("key", lambda _: True), {"version": "original"})
            digest.assert_called_once_with(target / "answer")
        self.assertEqual(source.read_bytes(), b"original")
        self.assertFalse(backup.exists())
        self.assertEqual(list(cache.kept.glob("new-*")), [])

    def _view_with_backup(self, case: str) -> FolderViewCache:
        root = self.root / case
        work = root / "work"
        work.mkdir(parents=True)
        wiki = root / "wiki"
        wiki.mkdir()
        (work / "answer").write_bytes(b"original")
        cache = FolderViewCache(root / "cache" / "views", wiki, work)
        cache.keep("key", {"version": "original"}, {"ready": True})
        os.replace(cache.kept / "key", cache.kept / ".backup-key")
        (work / "answer").unlink()
        return cache

    def _damaged_view(self, cache: FolderViewCache, damage: str) -> Path:
        target = cache.kept / "key"
        target.mkdir(mode=0o700)
        if damage == "writable":
            target.chmod(0o770)
        elif damage == "corrupt":
            (target / "view.json").write_text("{", encoding="utf-8")
        elif damage == "tampered":
            note = (cache.kept / ".backup-key" / "view.json").read_text(encoding="utf-8")
            (target / "view.json").write_text(note, encoding="utf-8")
            (target / "answer").write_bytes(b"tampered")
        return target

    def test_view_tidy_and_restore_recover_backup_beside_damaged_target(self) -> None:
        variants = ["empty", "corrupt", "tampered"]
        if files_have_owners():
            variants.append("writable")
        for damage in variants:
            with self.subTest(damage=damage):
                cache = self._view_with_backup(damage)
                target = self._damaged_view(cache, damage)
                backup = cache.kept / ".backup-key"
                cache._tidy("key")
                self.assertEqual((backup / "answer").read_bytes(), b"original")
                self.assertEqual(cache.restore("key", lambda _: True), {"version": "original"})
                self.assertEqual((cache.work / "answer").read_bytes(), b"original")
                self.assertEqual((target / "answer").read_bytes(), b"original")
                self.assertFalse(backup.exists())

    def test_view_keep_replaces_damaged_target_beside_backup(self) -> None:
        for damage in ("empty", "corrupt"):
            with self.subTest(damage=damage):
                cache = self._view_with_backup(damage)
                target = self._damaged_view(cache, damage)
                (cache.work / "answer").write_bytes(b"replacement")
                cache.keep("key", {"version": "replacement"})
                self.assertEqual((target / "answer").read_bytes(), b"replacement")
                self.assertFalse((cache.kept / ".backup-key").exists())
                self.assertEqual(cache.restore("key", lambda _: True), {"version": "replacement"})

    def test_view_publish_failure_preserves_backup_beside_tampered_target(self) -> None:
        cache = self._view_with_backup("tampered")
        target = self._damaged_view(cache, "tampered")
        backup = cache.kept / ".backup-key"
        (cache.work / "answer").write_bytes(b"replacement")
        real_replace = os.replace

        def refuse_publish_and_rollback(src: Path, dst: Path) -> None:
            if dst == target:
                raise OSError("rename failed")
            real_replace(src, dst)

        with patch.object(os, "replace", refuse_publish_and_rollback):
            cache.keep("key", {"version": "replacement"})
        self.assertFalse(target.exists())
        self.assertEqual((backup / "answer").read_bytes(), b"original")
        self.assertEqual(cache.restore("key", lambda _: True), {"version": "original"})
        self.assertEqual((cache.work / "answer").read_bytes(), b"original")

    def _assert_view_reads_skip_untrusted_cache(self, cache: FolderViewCache) -> None:
        lock = cache.kept / ".view.lock"
        backup = cache.kept / ".backup-key"
        self.assertFalse(lock.exists())
        with patch.object(Path, "iterdir", side_effect=AssertionError("cache was listed")):
            self.assertIsNone(cache.restore("key", lambda _: True))
            self.assertIsNone(cache.last())
        self.assertFalse(lock.exists())
        self.assertFalse((cache.kept / "key").exists())
        self.assertEqual((backup / "answer").read_bytes(), b"original")
        self.assertFalse((cache.work / "answer").exists())

    @unittest.skipUnless(files_have_owners(), "POSIX modes are required")
    def test_view_reads_skip_group_writable_cache_ancestors(self) -> None:
        for index in range(3):
            with self.subTest(ancestor=index):
                cache = self._view_with_backup(str(index))
                (cache.kept / ".view.lock").unlink()
                folder = (cache.base.parent, cache.base, cache.kept)[index]
                folder.chmod(0o770)
                self._assert_view_reads_skip_untrusted_cache(cache)

    def test_view_reads_skip_linked_cache_ancestors(self) -> None:
        for index in range(3):
            with self.subTest(ancestor=index):
                cache = self._view_with_backup(str(index))
                (cache.kept / ".view.lock").unlink()
                folder = (cache.base.parent, cache.base, cache.kept)[index]
                moved = folder.with_name(folder.name + "-moved")
                folder.rename(moved)
                try:
                    folder.symlink_to(moved, target_is_directory=True)
                except (OSError, NotImplementedError):
                    self.skipTest("directory symlinks are unavailable")
                self._assert_view_reads_skip_untrusted_cache(cache)

    def test_view_restore_rejects_unfit_target_without_hashing(self) -> None:
        cache = self._view_with_backup("unfit")
        os.replace(cache.kept / ".backup-key", cache.kept / "key")
        with patch.object(view_cache, "_file_sha256", wraps=view_cache._file_sha256) as digest:
            self.assertIsNone(cache.restore("key", lambda _: False))
        digest.assert_not_called()
        self.assertFalse((cache.work / "answer").exists())
