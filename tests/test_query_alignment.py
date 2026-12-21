"""Tests for logical-form query operators and Korean term alignment."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.clock import FixedClock  # noqa: E402
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from kagkit.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from kagkit.application.query_uc import execute_query  # noqa: E402
from kagkit.domain.alignment import expand_terms, strip_korean_particle  # noqa: E402
from kagkit.domain.logical_form import parse_plan  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402


class TestQueryAlignment(unittest.TestCase):
    def test_korean_particle_stripping(self) -> None:
        self.assertEqual(strip_korean_particle("환불은"), "환불")
        self.assertEqual(strip_korean_particle("결제를"), "결제")
        self.assertEqual(strip_korean_particle("기간에서"), "기간")
        self.assertEqual(strip_korean_particle("쿠폰으로"), "쿠폰")
        # Short 1-char stems should not strip blindly.
        self.assertEqual(strip_korean_particle("원은"), "원은")

    def test_term_alignment_expands_synonym_and_isa(self) -> None:
        rows = Rows.empty()
        rows.upsert("concept", {"key": "refund", "phrase": "refund", "confidence": "heuristic"})
        rows.upsert("concept", {"key": "partial_refund", "phrase": "partial refund", "confidence": "heuristic"})
        rows.upsert("concept", {"key": "money_back", "phrase": "money back", "confidence": "heuristic"})
        rows.upsert("term", {"term": "환불", "concept": "refund", "origin": "owner", "evidence": "", "confidence": "heuristic"})
        rows.upsert("concept_rel", {"src": "partial_refund", "rel": "isA", "dst": "refund", "evidence": "", "confidence": "heuristic"})
        rows.upsert("concept_rel", {"src": "refund", "rel": "synonym", "dst": "money_back", "evidence": "", "confidence": "heuristic"})

        expanded, _ = expand_terms("환불은 어떻게?", rows, use_alignment=True)
        self.assertIn("refund", expanded)
        self.assertIn("partial", expanded)
        self.assertIn("money", expanded)

        plain, _ = expand_terms("환불은 어떻게?", rows, use_alignment=False)
        self.assertNotIn("partial", plain)

    def test_plan_rejects_unknown_op_var_and_budget(self) -> None:
        with self.assertRaises(ValueError):
            parse_plan({"question": "q", "steps": [{"op": "Magic", "args": {}, "out": "s1"}]})
        with self.assertRaises(ValueError):
            parse_plan({"question": "q", "steps": [{"op": "Expand", "args": {"var": "missing", "depth": 1}, "out": "s1"}]})
        with self.assertRaises(ValueError):
            parse_plan({"question": "q", "steps": [{"op": "Seed", "args": {"text": "x"}, "out": "s1"}, {"op": "Expand", "args": {"var": "s1", "depth": 3}, "out": "s2"}]})
        too_many = [{"op": "Seed", "args": {"text": "x"}, "out": f"s{i}"} for i in range(13)]
        with self.assertRaises(ValueError):
            parse_plan({"question": "q", "steps": too_many}, max_steps=12)

    def test_query_all_operators_and_stale_exit_codes(self) -> None:
        kb_dir = ROOT / "examples" / "shop" / "kb"
        fs = LocalFS(ROOT)
        codec = SqlDumpCodec()
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        store = SqliteStore(str(kb_dir / "kb.db"))
        adapters = {"code": CodeEvidenceAdapter(), "doc": DocEvidenceAdapter()}
        # Ensure built store exists.
        if store.fingerprint() is None:
            self.skipTest("examples/shop/kb/kb.db not built")

        plan = parse_plan(
            {
                "question": "환불 가능 기간은 어디서 검사해?",
                "steps": [
                    {"op": "Seed", "args": {"text": "환불 가능 기간은 어디서 검사해?", "limit": 8}, "out": "s1"},
                    {"op": "Filter", "args": {"var": "s1", "field": "type", "op": "==", "value": "function"}, "out": "fns"},
                    {"op": "Expand", "args": {"var": "fns", "dir": "both", "depth": 2}, "out": "g"},
                    {"op": "Path", "args": {"a": "fns", "b": "g", "max": 4}, "out": "p"},
                    {"op": "Sort", "args": {"var": "fns", "field": "label"}, "out": "sorted"},
                    {"op": "Count", "args": {"var": "fns", "by": "type"}, "out": "cnt"},
                    {"op": "Chunks", "args": {"var": "fns"}, "out": "chk"},
                    {"op": "Source", "args": {"var": "fns", "context": 3}, "out": "src"},
                    {"op": "Drift", "args": {"var": "fns"}, "out": "dr"},
                    {"op": "Output", "args": {"vars": ["sorted", "cnt", "p", "chk", "src", "dr"]}, "out": "out"},
                ],
            }
        )
        res = execute_query(
            fs=fs,
            codec=codec,
            store=store,
            clock=FixedClock(datetime.now(timezone.utc)),
            pack=pack,
            evidence_adapters=adapters,
            kb_dir=str(kb_dir),
            dump_dir=str(kb_dir / "dumps"),
            plan=plan,
        )
        self.assertTrue(res.ok, res.errors)
        self.assertTrue(any("refunds.py:" in c for c in res.citations), res.citations)

        # Stale fetch clock (+2 hours) returns exit code 4 when Source/Drift step runs.
        future_clock = FixedClock(datetime.now(timezone.utc) + timedelta(hours=2))
        stale_res = execute_query(
            fs=fs,
            codec=codec,
            store=store,
            clock=future_clock,
            pack=pack,
            evidence_adapters=adapters,
            kb_dir=str(kb_dir),
            dump_dir=str(kb_dir / "dumps"),
            plan=plan,
        )
        self.assertFalse(stale_res.ok)
        self.assertEqual(stale_res.exit_code, 4)


if __name__ == "__main__":
    unittest.main()
