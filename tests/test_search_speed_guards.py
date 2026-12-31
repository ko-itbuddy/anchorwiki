"""Regression tests for view-cache linking, bounded chunk body FTS, redaction fast path, and seed prefetch."""

from __future__ import annotations

import errno
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401
from gungye_wiki.adapters.cache.view_cache import FolderViewCache  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.application.findings import Found  # noqa: E402
from gungye_wiki.application.seed_uc import in_order  # noqa: E402
from gungye_wiki.application.wiki_reads import SoFar  # noqa: E402
from gungye_wiki.domain.found_rows import QueryOutcome  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.redaction import MASK, find_values, mask_tree, mask_values  # noqa: E402


class TestViewCacheRestore(unittest.TestCase):
    def _setup_cache(self, tmp: str) -> tuple[FolderViewCache, Path, Path, str]:
        base = Path(tmp) / "cache" / "views"
        kb = Path(tmp) / "kb"
        work = Path(tmp) / "work"
        kb.mkdir(parents=True)
        work.mkdir(parents=True)
        (work / "full").mkdir()
        (work / "full" / "store.dat").write_bytes(b"immutable-payload-1")
        (work / "notes").mkdir()
        (work / "notes" / "findings.dat").write_bytes(b"findings-payload-2")
        cache = FolderViewCache(base, kb, work)
        key = "a" * 32
        cache.keep(key, {"current": False, "inputs": []})
        return cache, kb, work, key

    def test_restore_links_and_preserves_integrity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache, _, work, key = self._setup_cache(tmp)
            restored_work = Path(tmp) / "work2"
            restored_work.mkdir()
            cache2 = FolderViewCache(cache.base, cache.kb_dir, restored_work)
            meta = cache2.restore(key, lambda m: True)
            self.assertIsNotNone(meta)
            src = cache.kept / key / "full" / "store.dat"
            dst = restored_work / "full" / "store.dat"
            self.assertEqual(dst.read_bytes(), b"immutable-payload-1")
            if hasattr(os, "link"):
                self.assertEqual(src.stat().st_ino, dst.stat().st_ino)

    def test_restore_rejects_tampered_file_without_leaving_partial_links(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache, _, _, key = self._setup_cache(tmp)
            tampered = cache.kept / key / "notes" / "findings.dat"
            tampered.write_bytes(b"findings-payload-X")
            clean_work = Path(tmp) / "clean"
            clean_work.mkdir()
            cache2 = FolderViewCache(cache.base, cache.kb_dir, clean_work)
            self.assertIsNone(cache2.restore(key, lambda m: True))
            self.assertEqual(list(clean_work.rglob("*")), [])

    def test_restore_falls_back_to_copy_on_exdev(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache, _, _, key = self._setup_cache(tmp)
            clean_work = Path(tmp) / "copy_work"
            clean_work.mkdir()
            cache2 = FolderViewCache(cache.base, cache.kb_dir, clean_work)
            with mock.patch("os.link", side_effect=OSError(errno.EXDEV, "cross-device link")):
                meta = cache2.restore(key, lambda m: True)
            self.assertIsNotNone(meta)
            self.assertEqual((clean_work / "full" / "store.dat").read_bytes(), b"immutable-payload-1")


class TestRedactionFastPath(unittest.TestCase):
    def test_all_secret_categories_remain_masked(self) -> None:
        samples = [
            "-----BEGIN " + "RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END " + "RSA PRIVATE KEY-----",
            "AKIA" + "0123456789ABCDEF",
            "ghp_" + "A" * 36,
            "github_pat_" + "B" * 32,
            "glpat-" + "C" * 24,
            "sk-" + "D" * 24,
            "sk_live_" + "E" * 20,
            "rk_live_" + "F" * 20,
            "figd_" + "G" * 24,
            "ATATT" + "H" * 24,
            "xoxb-" + "1234567890-abcdef",
            "AIza" + "I" * 35,
            "npm_" + "J" * 36,
            "hf_" + "K" * 32,
            "pypi-" + "L" * 52,
            "https://alice:" + "s3cr3tPass@" + "example.invalid/repo",
            "IDENTIFIED BY 'DbPass123!'",
            'api_key = "superSecretValue99"',
            "password: plainSecretValue99",
        ]
        for text in samples:
            with self.subTest(prefix=text[:12]):
                self.assertTrue(find_values(text), text[:24])
                self.assertIn(MASK, mask_values(text))

        self.assertEqual(mask_tree({"password": "MyRealPassword"}), {"password": MASK})
        self.assertEqual(mask_tree({"label": "normal function name", "summary": "handles refund"}), {"label": "normal function name", "summary": "handles refund"})
        self.assertEqual(find_values(""), [])


class TestSearchChunksByTitle(unittest.TestCase):
    def test_by_title_flag_and_empty_result(self) -> None:
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "store.dat"
            store = SqliteStore(str(db))
            rows = Rows.empty()
            rows.upsert("source", {"name": "docs", "kind": "doc", "location": tmp, "main_branch": "", "settings_json": "{}"})
            rows.upsert(
                "chunk",
                {
                    "chunk_id": "docs:a.md#1",
                    "source": "docs",
                    "locator_json": '{"doc_id":"a.md","section":"RefundPolicy","paragraph":1}',
                    "anchor_json": '{"sha256":"' + "0" * 64 + '"}',
                    "parent_id": None,
                    "text": "General customer terms without the heading word.",
                },
            )
            rows.upsert(
                "chunk",
                {
                    "chunk_id": "docs:b.md#1",
                    "source": "docs",
                    "locator_json": '{"doc_id":"b.md","section":"Shipping","paragraph":1}',
                    "anchor_json": '{"sha256":"' + "0" * 64 + '"}',
                    "parent_id": None,
                    "text": "RefundPolicy takes seven calendar days.",
                },
            )
            store.rebuild(rows, pack=pack, fingerprint="fp")
            hits = {h["chunk_id"]: h["by_title"] for h in store.search_chunks(["RefundPolicy"], limit=10)}
            self.assertEqual(hits, {"docs:a.md#1": True, "docs:b.md#1": False})
            self.assertEqual(store.search_chunks(["NoSuchTokenXYZ"], limit=10), [])


class TestSeedInOrderPrefetch(unittest.TestCase):
    def test_in_order_batches_decision_and_refuted_lookups(self) -> None:
        calls: list[str] = []
        n = 20
        items = [{"id": f"decision.d{i}", "type": "decision", "label": f"D{i}", "score": 1.0} for i in range(n)]
        data = {
            "decision": {
                item["id"]: {"state": "valid", "decided_on": "2026-01-01", "conflicts_with": [], "replaced_by": [], "problem": "", "authority": 2}
                for item in items
            },
            "refuted": {},
        }

        class _Store:
            def write_findings(self, found: Any) -> None:
                pass

            def findings(self, kind: str, keys: Any = None) -> dict[str, Any]:
                calls.append(kind)
                bucket = data.get(kind, {})
                return bucket if keys is None else {k: v for k, v in bucket.items() if k in set(keys)}

        class _Nodes:
            def of(self, ids: Any) -> dict[str, dict[str, Any]]:
                wanted = set(ids)
                return {it["id"]: it for it in items if it["id"] in wanted}

            def __getitem__(self, key: str) -> dict[str, Any]:
                return next(it for it in items if it["id"] == key)

        counter = _Store()
        wiki = SimpleNamespace(decisions=Found(counter, "decision"), refuted=Found(counter, "refuted"), nodes=_Nodes())
        so_far = SoFar(QueryOutcome(True, 0, "decisions"), [])
        in_order(wiki, so_far, items)  # type: ignore[arg-type]
        self.assertEqual(calls.count("decision"), 1, calls)
        self.assertEqual(calls.count("refuted"), 1, calls)


if __name__ == "__main__":
    unittest.main()
