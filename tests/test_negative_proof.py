"""Tests for canary-verified exhaustive search, negative proofs, cleanup canaries, and self-recursion."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - isolated test settings

from kagkit.application.negative_proof_uc import (  # noqa: E402
    build_negative_proof,
    is_negative_proof_stale,
    search_every_source,
    verify_cleanup_canary,
)
from kagkit.application.removal_uc import verify_before_cleanup  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402


class TestNegativeProof(unittest.TestCase):
    def test_broken_search_never_claims_none_found(self) -> None:
        files = {"app": ("aaa111", {"a.py": "def save_order():\n    return 1\n"})}
        res = search_every_source(Rows(), files, "missing_token", canary="definitely_absent_canary")
        self.assertFalse(res.canary_ok)
        self.assertEqual(res.verdict, "broken_search")
        with self.assertRaises(ValueError):
            build_negative_proof(res)

    def test_exhaustive_search_splits_known_unknown_and_detects_staleness(self) -> None:
        rows = Rows(tables={
            "evidence": [
                {"row_key": "node:fn.app/a.py::save", "seq": 1, "kind": "code", "source": "app", "locator_json": '{"path":"a.py","line":1,"line_end":2}', "anchor_json": "{}"},
            ],
        })
        files = {
            "app": ("aaa111", {"a.py": "def save():\n    return target_tbl\n", "b.py": "def other():\n    return target_tbl\n"}),
        }
        res = search_every_source(rows, files, "target_tbl", canary="def save")
        self.assertTrue(res.canary_ok)
        self.assertEqual(res.verdict, "found")
        self.assertEqual(res.known, ("app:a.py:2",))
        self.assertEqual(res.unknown, ("app:b.py:2",))

        neg = search_every_source(rows, files, "never_written_tbl", canary="def save")
        self.assertEqual(neg.verdict, "none_found")
        proof = build_negative_proof(neg)
        self.assertFalse(is_negative_proof_stale(proof, {"app": "aaa111"}))
        self.assertTrue(is_negative_proof_stale(proof, {"app": "bbb222"}))
        self.assertTrue(is_negative_proof_stale(proof, {}))

    def test_cleanup_canary_blocks_when_known_item_is_missed(self) -> None:
        ok, missed = verify_cleanup_canary(["a.py", "b.py"], lambda p: p == "a.py")
        self.assertFalse(ok)
        self.assertEqual(missed, ["b.py"])
        ok2, missed2 = verify_cleanup_canary(["a.py", "b.py"], lambda _p: True)
        self.assertTrue(ok2)
        self.assertEqual(missed2, [])

    def test_verify_before_cleanup_refuses_when_canary_fails(self) -> None:
        ok, err = verify_before_cleanup([], lambda _p: True)
        self.assertFalse(ok)
        self.assertIn("no known-present sample", err)
        ok2, err2 = verify_before_cleanup(["a.py", "b.py"], lambda p: p == "a.py")
        self.assertFalse(ok2)
        self.assertIn("b.py", err2)
        ok3, err3 = verify_before_cleanup(["a.py", "b.py"], lambda _p: True)
        self.assertTrue(ok3)
        self.assertEqual(err3, "")


if __name__ == "__main__":
    unittest.main()
