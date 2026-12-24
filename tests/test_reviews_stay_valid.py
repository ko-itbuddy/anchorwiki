"""A review holds for what a row says, by names. A number that a program gives to a row says nothing about it."""

from __future__ import annotations

import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from kagkit.adapters.clock import SystemClock
from kagkit.domain.row_hash import compute_row_sha256, confirmed_problems, latest_verdicts
from scripts._wiring import make_codec

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
PROOF = {
    "row_key": "edge:fn.a|calls|fn.b", "seq": 1, "kind": "code", "source": "shop",
    "locator_json": '{"path": "a.py", "line": 3}', "anchor_json": '{"commit": "aaa111"}',
}
# Hashes that stand in reviews of stored knowledge bases: another way to reckon them takes every confirmed row back.
STORED = {
    "node": ({"id": "fn.a", "type": "function", "label": "a", "summary": "adds", "attrs_json": "{}", "origin": "agent", "confidence": "heuristic"},
             [{**PROOF, "row_key": "node:fn.a"}], "1b8f97a71d18bf1e9f06dcb8e4772fbcba65cfb9ee199442c45a7872ba2d91a6"),
    "edge": ({"src": "fn.a", "rel": "calls", "dst": "fn.b", "origin": "extract", "confidence": "tool-checked"}, [PROOF, {**PROOF, "seq": 2, "source": "web"}], "eb6b4314c9284567bbd138d4d233be5d1740cfd916176d19437847a6dfc2c215"),
    "term": ({"term": "refund", "concept": "money_back", "origin": "human", "evidence": "", "confidence": "confirmed"}, [], "05d4e88d0f2e7453822b03af7ab9f1504233d35e5ca8a7ad03c16dbf553d9c27"),
}


class ReviewsStayValid(unittest.TestCase):
    def test_the_hash_of_a_row_is_the_one_that_stands_in_stored_reviews(self) -> None:
        for table, (row, evidence, stored) in STORED.items():
            with self.subTest(table):
                self.assertEqual(compute_row_sha256(table, row, evidence), stored)

    def test_every_review_of_the_examples_counts(self) -> None:
        for name in ("shop", "town-library"):
            with self.subTest(name):
                rows = make_codec("sqldump-4", clock=SystemClock()).read(str(EXAMPLES / name / "kb" / "dumps"))
                reviewed = {str(r["row_key"]) for r in rows.table("review")}
                self.assertGreater(len(reviewed), 50)
                self.assertEqual(reviewed - set(latest_verdicts(rows)), set())
                self.assertEqual(confirmed_problems(rows), {})


if __name__ == "__main__":
    unittest.main()
