"""Lessons: a corrected one never stands alone as if it held, and only a person's word takes one out of force."""

from __future__ import annotations

import unittest

from kagkit.application.review_uc import add_review_verdict, promote_row
from scripts._wiring import load_kb_context
from tests.test_log_index import NEXT, LogCase

THIRD = "2026-12-16.md"


class LessonCase(LogCase):
    def review(self, line: str, verdict: str = "pass", day: str = "2026-12-14") -> None:
        """As `anc log confirm` leaves it."""
        ctx = load_kb_context(str(self.kb), sources="skip")
        key = f"node:log.{day}.{line}"
        self.assertTrue(add_review_verdict(
            ctx.codec, ctx.clock, str(ctx.dump_dir), ctx.pack, row_key=key, verdict=verdict, reason="x", by_person=True).ok)
        if verdict == "pass":
            self.assertTrue(promote_row(ctx.codec, str(ctx.dump_dir), ctx.pack, key).ok)

    def state(self, line: str) -> tuple[str | None, str]:
        row = self.nodes()[line]
        return row.get("corrected_by"), row["confidence"]

    def settled(self) -> None:
        """The same lines again change no byte."""
        before = self.files()
        self.index()
        self.assertEqual(self.files(), before)


class TestCorrected(LessonCase):
    def test_the_old_one_says_what_corrected_it(self) -> None:
        self.write("## 교훈\n- [shop] 하루 짧았다 -> 하루를 더한다 (by: person) ^l1\n")
        self.write("## 교훈\n- [shop] 더해도 틀렸다 -> 공휴일 표를 읽는다 (corrects: ^l1, by: person) ^l2\n", NEXT)
        self.index()
        self.assertEqual(self.state("l1"), ("log.2026-12-15.l2", "tool-checked"))
        self.assertEqual(self.state("l2"), (None, "tool-checked"))
        old = next(n for n in self.rows().table("node") if n["id"] == "log.2026-12-14.l1")
        self.assertTrue(old["summary"].startswith("[corrected by log.2026-12-15.l2] "), old["summary"])
        self.assertEqual(old["label"], "하루를 더한다")
        proof = [e for e in self.rows().table("evidence") if e["row_key"] == "node:log.2026-12-14.l1"]
        self.assertEqual(len(proof), 2)
        self.settled()

    def test_a_line_of_a_model_corrects_only_when_a_person_confirms_it(self) -> None:
        for by in ("person", "agent"):
            with self.subTest(old=by):
                self.write(f"## 교훈\n- [shop] 하루 짧았다 -> 하루를 더한다 (by: {by}) ^l1\n")
                self.write("## 교훈\n- [shop] 더해도 틀렸다 -> 공휴일 표를 읽는다 (corrects: ^l1, by: agent) ^l2\n", NEXT)
                self.index()
                self.assertEqual(self.state("l1"), (None, "tool-checked" if by == "person" else "heuristic"))
                self.review("l2", day="2026-12-15")
                self.index()
                self.assertEqual(self.state("l1")[0], "log.2026-12-15.l2")
                self.settled()
                self.write("## 교훈\n- [shop] 다르게 -> 공휴일 표를 읽는다 (corrects: ^l1, by: agent) ^l2\n", NEXT)
                self.index()
                self.assertEqual(self.state("l1")[0], None)  # what was confirmed said something else

    def test_a_confirmed_lesson_of_a_model_stays_until_a_person_corrects_it(self) -> None:
        self.write("## 교훈\n- [shop] 하루 짧았다 -> 하루를 더한다 (by: agent) ^l1\n")
        self.index()
        self.review("l1")
        self.write("## 교훈\n- [shop] 더해도 틀렸다 -> 공휴일 표를 읽는다 (corrects: ^l1, by: agent) ^l2\n", NEXT)
        self.index()
        self.assertEqual(self.state("l1"), (None, "confirmed"))
        self.settled()
        self.review("l2", day="2026-12-15")
        self.index()
        self.assertEqual(self.state("l1"), ("log.2026-12-15.l2", "heuristic"))  # nobody confirmed that it says this
        self.settled()

    def test_a_chain_and_two_that_correct_the_same(self) -> None:
        self.write("## 교훈\n- [shop] 하나 -> 가 (by: person) ^l1\n")
        self.write("## 교훈\n- [shop] 둘 -> 나 (corrects: ^l1, by: agent) ^l2\n", NEXT)
        self.write("## 교훈\n- [shop] 셋 -> 다 (corrects: ^l2, by: person) ^l3\n- [shop] 넷 -> 라 (corrects: ^l1, by: person) ^l4\n", THIRD)
        self.index()
        self.assertEqual(self.state("l2")[0], "log.2026-12-16.l3")
        self.assertEqual(self.state("l1")[0], "log.2026-12-16.l4")
        self.settled()
        self.review("l4", "refuted", "2026-12-16")
        self.index()
        self.assertEqual(self.state("l1")[0], None)
        self.settled()

    def test_nobody_writes_it_by_hand(self) -> None:
        self.write("## 교훈\n- [shop] 하나 -> 가 (corrected_by: ^l2, by: person) ^l1\n")
        self.assertIn("no key 'corrected_by'", self.index(5))


if __name__ == "__main__":
    unittest.main()
