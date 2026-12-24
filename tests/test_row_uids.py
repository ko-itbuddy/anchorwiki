"""The number of a row: who gets which, and what a write keeps."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

import tests  # noqa: F401 - settings of its own
from kagkit.adapters.clock import FixedClock
from kagkit.adapters.row_ids import RowIds
from kagkit.domain import tsid
from kagkit.domain.model import Rows
from kagkit.domain.row_uids import assign, first_key

NOW = datetime(2027, 1, 1, tzinfo=timezone.utc)


def node(name: str, **more: str) -> dict:
    return {"id": name, "type": "function", "label": name, "summary": "", "attrs_json": "{}", "origin": "extract", "confidence": "heuristic", **more}


def proof(owner: str, seq: int, place: str, line: int = 1) -> dict:
    return {"row_key": f"node:{owner}", "seq": seq, "kind": "code", "source": "shop",
            "locator_json": f'{{"line":{line},"path":"{place}"}}', "anchor_json": f'{{"sha256":"{place}"}}'}


def review(owner: str, count: int, verdict: str, reason: str = "") -> dict:
    return {"row_key": f"node:{owner}", "round": count, "verdict": verdict, "row_sha256": "0" * 64, "reason": reason,
            "reviewer_checklist_version": "2", "reviewed_at": "2027-01-01T00:00:00+00:00"}


def first(table: str, row: dict, turn: int = 0) -> int:
    return tsid.from_key(table, first_key(table, row), turn)


def ids(*taken: int) -> RowIds:
    return RowIds(FixedClock(NOW), set(taken), chance=lambda n: b"\0" * n)


class Write(unittest.TestCase):
    def given(self, new: dict, stored: dict | None = None, uids: dict | None = None, **more) -> dict:
        uids = uids or {}
        return assign(Rows(new), Rows(stored or {}), uids, ids(*uids.values()), **more)

    def test_two_branches_that_draw_the_same_row_give_it_the_same_number(self) -> None:
        rows = {"node": [node("f")], "evidence": [proof("f", 1, "a.py")]}
        moved_text = {"node": [node("f")], "evidence": [proof("f", 3, "a.py", line=9)]}
        self.assertEqual(sorted(self.given(rows).values()), sorted(self.given(moved_text).values()))

    def test_a_review_gets_its_number_from_the_time(self) -> None:
        self.assertGreaterEqual(self.given({"node": [node("f")], "review": [review("f", 1, "pass")]})[("review", ("node:f", 1))], tsid.FIRST)

    def test_a_row_that_changes_keeps_its_number(self) -> None:
        stored = {"node": [node("f")], "evidence": [proof("f", 1, "a.py")]}
        uids = self.given(stored)
        changed = {"node": [node("f", summary="pays")], "evidence": [proof("f", 1, "b.py")]}
        self.assertEqual(self.given(changed, stored, uids), uids)

    def test_evidence_keeps_its_number_when_its_count_changes(self) -> None:
        stored = {"node": [node("f")], "evidence": [proof("f", 1, "a.py"), proof("f", 2, "b.py")]}
        uids = self.given(stored)
        after = self.given({"node": [node("f")], "evidence": [proof("f", 1, "b.py")]}, stored, uids)
        self.assertEqual(after[("evidence", ("node:f", 1))], uids[("evidence", ("node:f", 2))])

    def test_a_renamed_row_takes_its_number_along_and_a_new_one_under_the_old_name_gets_another(self) -> None:
        stored = {"node": [node("f")], "evidence": [proof("f", 1, "a.py")]}
        uids = self.given(stored)
        new = {"node": [node("g"), node("f", summary="another one")], "evidence": [proof("g", 1, "a.py"), proof("f", 1, "z.py")]}
        after = self.given(new, stored, uids, moved={"node:g": ["node:f"]})
        self.assertEqual(after[("node", ("g",))], first("node", node("f")))
        self.assertEqual(after[("node", ("f",))], first("node", node("f"), 1))
        self.assertEqual(after[("evidence", ("node:g", 1))], uids[("evidence", ("node:f", 1))])
        self.assertEqual(len(set(after.values())), 4)

    def test_a_row_that_comes_back_has_the_number_it_had(self) -> None:
        kept = review("f", 1, "pass", "good")
        held = [("node", node("f"), 77), ("review", kept, 78)]
        after = self.given({"node": [node("f")], "review": [{**kept, "round": 2}]}, held=held)
        self.assertEqual(after, {("node", ("f",)): 77, ("review", ("node:f", 2)): 78})


if __name__ == "__main__":
    unittest.main()
