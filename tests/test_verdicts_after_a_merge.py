"""A verdict that did not pass a row stands on both sides of a merge: whatever the order of the rounds is, one rule says which review counts."""

from __future__ import annotations

import json
import sys
import unittest

import tests  # noqa: F401 - settings of its own
from gungye_wiki.domain.model import MODEL, PERSON, Rows
from gungye_wiki.domain.row_hash import compute_row_sha256, confirmed_problems, deciding, latest_verdicts
from gungye_wiki.domain.row_uids import settle_lines
from scripts import answer, check, promote, query
from tests.living_codec import said_by_files
from tests.test_map_kb import run
from tests.test_merge_row_by_row import F, G, H, TwoClones, function, plus, proof, summary
from tests.test_review_stands import CANCEL, ROW, Shop

NOW = compute_row_sha256("node", function(F, "said before"), [proof(F, "a.py")])
CHECKLIST = "1"


def said(verdict: str, number: int, by: str = CHECKLIST, sha: str = NOW, minute: int = 0) -> dict:
    return {"row_key": F, "round": number, "verdict": verdict, "row_sha256": sha, "reason": f"{verdict} {number} {by}", "reviewer_checklist_version": by,
            "reviewed_at": f"2026-12-02T00:{minute:02d}:00+00:00"}


def merged(*sides: list[dict]) -> list[dict]:
    rows = [row for side in sides for row in side]
    return settle_lines("review", rows, list(range(1, len(rows) + 1)))[0]


class OneRule(unittest.TestCase):
    def counts(self, *sides: list[dict]) -> str:
        found = {str(one["verdict"]) for order in (sides, sides[::-1]) if (one := deciding(merged(*order), NOW))}
        self.assertEqual(len(found), 1)
        return found.pop()

    def test_two_passes_of_models_do_not_outvote_what_did_not_pass(self) -> None:
        for verdict in ("refuted", "unresolved"):
            with self.subTest(verdict):
                self.assertEqual(self.counts([said("pass", 1), said("pass", 2)], [said(verdict, 1)]), verdict)

    def test_a_person_lifts_it_and_refutes_as_before(self) -> None:
        self.assertEqual(self.counts([said("refuted", 1)], [said("pass", 1), said("pass", 2, PERSON)]), "pass")
        self.assertEqual(self.counts([said("refuted", 1, PERSON)], [said("pass", 1), said("pass", 2)]), "refuted")

    def test_a_verdict_on_another_content_says_nothing_of_this_one(self) -> None:
        self.assertEqual(self.counts([said("refuted", 1, sha="0" * 64)], [said("pass", 1), said("pass", 2)]), "pass")


class ThroughGit(TwoClones):
    def reviewed(self, verdict: str, *, stops: bool) -> Rows:
        def confirmed(tables: dict[str, list[dict]]) -> None:
            next(row for row in tables["node"] if f"node:{row['id']}" == F)["confidence"] = "confirmed"

        # Round 1 is the review of another content that both clones have.
        self.store(self.one, plus("review", said(verdict, 2, minute=9)), *([summary(H, "of one")] if stops else []))
        self.store(self.two, confirmed, plus("review", said("pass", 2, minute=1), said("pass", 3, minute=2)), *([summary(G, "of two")] if stops else []))
        self.commit(self.one)
        self.commit(self.two)
        self.git(self.two, "fetch", "-q", str(self.one.parent), "main")
        code, out = self.git(self.two, "merge", "FETCH_HEAD")
        self.assertEqual(code != 0, stops, out)
        return self.joined().rows if stops else said_by_files(str(self.two / "dumps")).rows

    def test_the_verdict_stands(self) -> None:
        for stops in (False, True):
            for verdict in ("refuted", "unresolved"):
                with self.subTest(verdict, stops=stops):
                    self.setUp()
                    rows = self.reviewed(verdict, stops=stops)
                    self.assertEqual(rows.get("node", (F[5:],))["confidence"], "confirmed")
                    self.assertEqual(len([r for r in rows.table("review") if r["row_key"] == F]), 4)
                    self.assertEqual(latest_verdicts(rows)[F]["verdict"], verdict)
                    self.assertIn(repr(verdict), confirmed_problems(rows)[F])


class WhatReadersSay(Shop):
    def joined_with(self, verdict: str) -> None:
        """The rows as a merge leaves them: confirmed after two passes here, and one verdict of the other side between them."""
        self.confirm()
        rows = self.rows()
        first = next(r for r in rows.table("review") if r["row_key"] == ROW)
        self.assertNotEqual(first["reviewer_checklist_version"], PERSON)
        rows.upsert("review", {**first, "round": int(first["round"]) + 1, "verdict": verdict, "reason": "of the other side"})
        rows.upsert("review", {**first, "round": int(first["round"]) + 2, "reason": "read again"})
        self.write(rows)

    def assertNotConfirmed(self, verdict: str) -> None:  # noqa: N802 - as those of unittest
        code, out, err = run(check.main, "--kb", str(self.kb))
        self.assertNotEqual(code, 0)
        line = next(x for x in (out + err).splitlines() if "C9_confirmed_reviewed" in x)
        for part in ("FAIL", ROW, verdict):
            self.assertIn(part, line)
        code, _, err = run(promote.main, ROW, "--kb", str(self.kb))
        self.assertEqual(code, 1)
        self.assertIn(verdict, err)
        self.assertNotIn(f"[confirmed:{MODEL}] {CANCEL} ", run(query.main, "cancel_order", "--kb", str(self.kb))[1])
        packet = json.loads(self.ok(answer, "cancel_order", "--format", "json"))
        self.assertNotIn((CANCEL, "confirmed"), [(f["id"], f["confidence"]) for f in packet["facts"]])

    def test_refuted(self) -> None:
        self.joined_with("refuted")
        self.assertNotConfirmed("refuted")

    def test_left_open(self) -> None:
        self.joined_with("unresolved")
        self.assertNotConfirmed("unresolved")
        self.assertEqual(self.shown(), {"heuristic"})


if __name__ == "__main__":
    sys.exit(unittest.main())
