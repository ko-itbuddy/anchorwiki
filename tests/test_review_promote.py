"""Tests for adversarial review, promote gateway, C9, and C10."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, faults_of  # noqa: E402
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.application.check_uc import run_checks  # noqa: E402
from gungye_wiki.application.gateway import init_kb, record_row  # noqa: E402
from gungye_wiki.application.review_uc import (  # noqa: E402
    add_review_verdict,
    next_review_item,
    promote_row,
)
from tests.hashes import sha_of  # noqa: E402


class TestReviewPromote(unittest.TestCase):
    def _setup_kb(self, tmp: Path) -> tuple[LocalFS, WikiCodec, SqliteStore, FixedClock, object, Path]:
        kb_dir = tmp / "kb"
        pack_path = ROOT / "packs" / "code-repo"
        fs = LocalFS(ROOT)
        loader = TomlPackLoader()
        codec = WikiCodec()
        clock = FixedClock(datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc))
        init_kb(
            fs,
            loader,
            codec,
            clock,
            kb_dir=str(kb_dir),
            pack_rel="packs/code-repo",
            pack_abs=str(pack_path),
        )
        pack = loader.load(str(pack_path))
        store = SqliteStore(str(kb_dir / "kb.db"))
        dump_dir = str(kb_dir / "dumps")
        record_row(
            codec,
        dump_dir,
            pack, faults_of,
            "source",
            {"name": "s1", "kind": "code", "location": "../code", "main_branch": "main", "settings_json": "{}"},
        )
        record_row(
            codec,
        dump_dir,
            pack, faults_of,
            "node",
            {
                "id": "fn.a",
                "type": "function",
                "label": "check_refund_window",
                "summary": "7 days",
                "attrs_json": '{"path":"refunds.py","symbol":"check_refund_window"}',
                "origin": "agent",
                "confidence": "heuristic",
            },
            [
                {
                    "kind": "code",
                    "source": "s1",
                    "locator_json": {"path": "refunds.py", "line": 12, "line_end": 14},
                    "anchor_json": {"commit": "aaa111", "sha256": "deadbeef" * 8},
                }
            ],
        )
        record_row(
            codec,
        dump_dir,
            pack, faults_of,
            "concept_rel",
            {"src": "partial_refund", "rel": "isA", "dst": "refund", "evidence": "doc", "confidence": "heuristic"},
        )
        build_kb(codec, store, clock, dump_dir, pack)
        return fs, codec, store, clock, pack, kb_dir

    def test_refuted_and_hash_mismatch_and_max_rounds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fs, codec, store, clock, pack, kb_dir = self._setup_kb(Path(tmp))
            dump_dir = str(kb_dir / "dumps")
            rk = "node:fn.a"

            # Unreviewed promote fails.
            self.assertFalse(promote_row(codec, dump_dir, pack, faults_of, rk).ok)

            # Refuted verdict -> promote fails.
            self.assertTrue(
                add_review_verdict(
                    codec,
        clock, dump_dir, pack, faults_of, row_key=rk, verdict="refuted", reason="wrong window"
                ).ok
            )
            self.assertFalse(promote_row(codec, dump_dir, pack, faults_of, rk).ok)

            def verdict(verdict: str, reason: str):
                return add_review_verdict(codec, clock, dump_dir, pack, faults_of, row_key=rk, expected_sha256=sha_of(dump_dir, rk), verdict=verdict, reason=reason)

            def say(summary: str) -> None:
                row = dict(codec.read(dump_dir).get("node", ("fn.a",)), summary=summary, origin="agent", confidence="heuristic")
                self.assertTrue(record_row(codec, dump_dir, pack, faults_of, "node", row).ok)

            # The same content cannot be passed by asking again; another one can.
            self.assertFalse(verdict("pass", "matches 7 days").ok)
            say("10 days")
            self.assertTrue(verdict("pass", "matches 10 days").ok)

            # The row changes after the pass -> promote fails due to hash mismatch.
            say("14 days mutated")
            bad_p = promote_row(codec, dump_dir, pack, faults_of, rk)
            self.assertFalse(bad_p.ok)
            self.assertIn("sha256", bad_p.error)

            # Round 3 passes at new hash -> promote succeeds.
            self.assertTrue(
                add_review_verdict(
                    codec,
        clock, dump_dir, pack, faults_of, row_key=rk, expected_sha256=sha_of(dump_dir, rk), verdict="pass", reason="re-verified"
                ).ok
            )
            ok_p = promote_row(codec, dump_dir, pack, faults_of, rk)
            self.assertTrue(ok_p.ok, ok_p.error)

            # C9 and C10 both pass now.
            build_kb(codec, store, clock, dump_dir, pack)
            checks = {
                r.name: r
                for r in run_checks(
                    fs=fs,
                    codec=codec,
                    store=store,
                    pack=pack,
                    check_rows=faults_of,
                    kb_dir=str(kb_dir),
                    dump_dir=dump_dir,
                    enable_review_checks=True,
                )
            }
            self.assertTrue(checks["C9_confirmed_reviewed"].ok, checks["C9_confirmed_reviewed"].detail)
            self.assertTrue(checks["C10_no_isa_cycles"].ok, checks["C10_no_isa_cycles"].detail)

    def test_round_limit_counts_each_content_separately(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fs, codec, store, clock, pack, kb_dir = self._setup_kb(Path(tmp))
            dump_dir = str(kb_dir / "dumps")
            rk = "node:fn.a"

            def refute():
                return add_review_verdict(
                    codec, clock, dump_dir, pack, faults_of, row_key=rk, verdict="refuted", reason="no"
                )

            def rewrite(summary: str) -> None:
                row = dict(codec.read(dump_dir).get("node", ("fn.a",)), summary=summary)
                self.assertTrue(record_row(codec, dump_dir, pack, faults_of, "node", row).ok)

            def queued() -> list[int]:
                item = next_review_item(codec.read(dump_dir))
                return [item.next_round] if item and item.row_key == rk else []

            # Pass the seeded rows that sort ahead, so the queue shows the node.
            while (item := next_review_item(codec.read(dump_dir))).row_key != rk:
                res = add_review_verdict(
                    codec, clock, dump_dir, pack, faults_of, row_key=item.row_key, expected_sha256=sha_of(dump_dir, item.row_key), verdict="pass", reason="ok"
                )
                self.assertTrue(res.ok, res.error)
            for _ in range(3):
                self.assertTrue(refute().ok)
            rejected = refute()
            self.assertFalse(rejected.ok)
            self.assertIn("max review rounds", rejected.error)
            self.assertEqual(queued(), [])

            rewrite("14 days")
            self.assertEqual(queued(), [4])
            res = refute()
            self.assertTrue(res.ok, res.error)

            rewrite("7 days")  # back to the content already reviewed three times
            self.assertFalse(refute().ok)
            self.assertEqual(queued(), [])

            build_kb(codec, store, clock, dump_dir, pack)
            self.assertEqual(
                sorted(int(r["round"]) for r in store.load_all().table("review") if r["row_key"] == rk), [1, 2, 3, 4]
            )

    def test_next_review_item_has_no_writer_note_and_isa_cycle_fails_c10(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fs, codec, store, clock, pack, kb_dir = self._setup_kb(Path(tmp))
            dump_dir = str(kb_dir / "dumps")
            item = next_review_item(codec.read(dump_dir))
            self.assertIsNotNone(item)
            self.assertNotIn("note", item.row)

            # Introduce isA cycle: partial_refund -> refund -> partial_refund
            record_row(
                codec,
        dump_dir,
                pack, faults_of,
                "concept_rel",
                {"src": "refund", "rel": "isA", "dst": "partial_refund", "evidence": "bad", "confidence": "heuristic"},
            )
            checks = {
                r.name: r
                for r in run_checks(
                    fs=fs,
                    codec=codec,
                    store=store,
                    pack=pack,
                    check_rows=faults_of,
                    kb_dir=str(kb_dir),
                    dump_dir=dump_dir,
                    enable_review_checks=True,
                )
            }
            self.assertFalse(checks["C10_no_isa_cycles"].ok)
            self.assertIn("cycle", checks["C10_no_isa_cycles"].detail)


if __name__ == "__main__":
    unittest.main()
