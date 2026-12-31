"""The number of a row: who gets which, and what a write keeps."""

from __future__ import annotations

import itertools
import unittest
from datetime import datetime, timezone

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.clock import FixedClock
from gungye_wiki.adapters.row_ids import RowIds
from gungye_wiki.domain import tsid
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.row_uids import assign, drop_old_places, first_key, key_of, one_row_each, settle_lines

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


class Merge(unittest.TestCase):
    def test_equal_counts_both_stay_and_the_stricter_verdict_is_the_later(self) -> None:
        rows, uids = [review("f", 1, "refuted"), review("f", 1, "pass")], [5, 9]
        self.assertEqual([(r["round"], r["verdict"], u) for r, u in zip(*settle_lines("review", rows, uids))], [(1, "pass", 9), (2, "refuted", 5)])

    def test_the_order_of_the_lines_does_not_matter(self) -> None:
        lines = [(proof("f", 1, "a.py"), 5), (proof("f", 2, "b.py"), 9), (proof("f", 2, "c.py"), 7), (proof("f", 2, "c.py", line=8), 7), (proof("g", 1, "a.py"), 3)]
        ends = {str(settle_lines("evidence", *map(list, zip(*order)))) for order in itertools.permutations(lines)}
        self.assertEqual(len(ends), 1)
        rows, uids = settle_lines("evidence", *map(list, zip(*lines)))
        self.assertEqual([(r["row_key"], r["seq"], u) for r, u in zip(rows, uids)], [("node:f", 1, 5), ("node:f", 2, 7), ("node:f", 3, 9), ("node:g", 1, 3)])

    def test_one_piece_of_evidence_that_says_two_things_is_left_to_a_person(self) -> None:
        with self.assertRaisesRegex(ValueError, "say different things"):
            settle_lines("evidence", [proof("f", 1, "a.py"), proof("f", 1, "b.py")], [5, 5])

    def test_of_two_numbers_of_one_row_the_one_from_an_earlier_name_stays_else_the_smaller(self) -> None:
        own, brought = first("node", node("g")), first("node", node("f"))
        self.assertEqual(settle_lines("node", [node("g"), node("g")], [own, brought])[1], [brought])
        self.assertEqual(settle_lines("node", [node("g"), node("g")], [tsid.FIRST + 9, tsid.FIRST + 5])[1], [tsid.FIRST + 5])

    def test_of_two_rows_with_one_number_the_renamed_one_keeps_it_and_it_is_told(self) -> None:
        shared = first("node", node("f"))
        for rows in ([node("f"), node("g")], [node("g"), node("f")]):
            uids = {"node": [shared, shared]}
            told = one_row_each({"node": rows}, uids)
            self.assertEqual(dict(zip([r["id"] for r in rows], uids["node"])), {"g": shared, "f": first("node", node("f"), 1)})
            self.assertEqual(told, [
                f"node:f has the number {tsid.to_text(first('node', node('f'), 1))} now: {tsid.to_text(shared)} belongs to node:g, which had it first; "
                "the next command that writes stores this"])
        self.assertEqual(key_of("node", node("f")), ("node", ("f",)))

    def test_a_review_at_a_key_without_a_row_goes_only_when_one_with_its_number_has_a_row(self) -> None:
        rows = {"node": [node("g")], "review": [review(n, c, "pass") for n, c in (("f", 1), ("g", 1), ("f", 2), ("x", 1), ("y", 1))]}
        uids = {"review": [5, 5, 6, 7, 7]}
        told = drop_old_places(rows, uids)
        self.assertEqual([(r["row_key"], r["round"]) for r in rows["review"]], [("node:g", 1), ("node:f", 2), ("node:x", 1), ("node:y", 1)])
        self.assertEqual(uids["review"], [5, 6, 7, 7])
        self.assertEqual(told, [
            f"review 1 of node:f is the older place of review 1 of node:g, which has the same number {tsid.to_text(5)}: it is left out, "
            "and the next command that writes takes its line away"])

    def test_no_review_goes_while_the_table_of_its_row_is_not_read(self) -> None:
        rows, uids = {"review": [review("f", 1, "pass"), review("g", 1, "pass")]}, {"review": [5, 5]}
        self.assertEqual((drop_old_places(rows, uids), len(rows["review"])), ([], 2))


if __name__ == "__main__":
    unittest.main()


if __name__ == "__main__":
    unittest.main()
