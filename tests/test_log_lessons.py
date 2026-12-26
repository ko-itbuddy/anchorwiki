"""Lessons: a corrected one never stands alone as if it held, and only a person's word takes one out of force."""

from __future__ import annotations

import unittest
from dataclasses import replace
from unittest import mock

from kagkit.adapters.clock import SystemClock
from kagkit.adapters.store.sqlite_store import faults_of  # noqa: E402
from kagkit.application.review_uc import add_review_verdict, promote_row
from scripts import log
from scripts._wiring import load_kb_context
from tests.test_log_ask import NOW
from tests.test_log_index import NEXT, LogCase

THIRD = "2026-12-16.md"


class LessonCase(LogCase):
    def review(self, line: str, verdict: str = "pass", day: str = "2026-12-14") -> None:
        """As `anc log confirm` leaves it."""
        ctx = load_kb_context(str(self.kb), sources="skip")
        key = f"node:log.{day}.{line}"
        self.assertTrue(add_review_verdict(
            ctx.codec, ctx.clock, str(ctx.dump_dir), ctx.pack, faults_of, row_key=key, verdict=verdict, reason="x", by_person=True).ok)
        if verdict == "pass":
            self.assertTrue(promote_row(ctx.codec, str(ctx.dump_dir), ctx.pack, faults_of, key).ok)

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
                self.write(f"## 교훈\n- [shop] 더해도 틀렸다 {by} -> 공휴일 표를 읽는다 (corrects: ^l1, by: agent) ^l2\n", NEXT)  # other words each time: a yes to these would count again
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
        self.assertEqual(self.state("l1"), ("log.2026-12-15.l2", "tool-checked"))  # the yes to its own words stays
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

    def test_a_yes_stays_when_the_correction_is_corrected_too(self) -> None:
        self.write("## 교훈\n- [shop] 하나 -> 가 (by: person) ^l1\n")
        for n, day in ((2, NEXT), (3, THIRD), (4, "2026-12-17.md")):
            self.write(f"## 교훈\n- [shop] 또 {n} -> 다음 {n} (corrects: ^l{n - 1}, by: agent) ^l{n}\n", day)
            self.index()
            self.assertEqual(self.state(f"l{n - 1}")[0], None)
            self.review(f"l{n}", day=day[:10])
            self.index()
            self.assertEqual([self.state(f"l{k}")[0] for k in range(1, n + 1)], [f"log.2026-12-{13 + k + 1}.l{k + 1}" for k in range(1, n)] + [None])
            self.settled()
        self.write("## 교훈\n- [shop] 다른 말 -> 다음 2 (corrects: ^l1, by: agent) ^l2\n", NEXT)
        self.index()
        self.assertEqual((self.state("l1")[0], self.state("l2")[1]), (None, "heuristic"))

    def test_a_confirmed_todo_of_a_model_stays_confirmed_when_it_ends(self) -> None:
        self.write("## 미룬 일\n- [shop] 다듬기 (by: agent) ^t1\n")
        self.index()
        self.review("t1")
        self.write("## 한 일\n- [shop] 다듬음 (ends: ^t1, by: person) ^a1\n", NEXT)
        self.index()
        self.assertEqual((self.nodes()["t1"]["status"], self.nodes()["t1"]["confidence"]), ("ended", "tool-checked"))
        self.settled()

    def refuse(self, line: str, day: str = "2026-12-14") -> str:
        """What the review of a model is told; "" when it is stored."""
        ctx = load_kb_context(str(self.kb), sources="skip")
        done = add_review_verdict(ctx.codec, ctx.clock, str(ctx.dump_dir), ctx.pack, faults_of, row_key=f"node:log.{day}.{line}", verdict="refuted", reason="x")
        return "" if done.ok else str(done.error)

    def test_a_model_refutes_only_what_nobody_stands_behind(self) -> None:
        self.write("## 교훈\n- [shop] 하나 -> 가 (by: person) ^l1\n- [shop] 둘 -> 나 (by: agent) ^l3\n- [shop] 셋 -> 다 (by: agent) ^l4\n")
        self.write("## 교훈\n- [shop] 넷 -> 라 (corrects: ^l1, by: person) ^l2\n", NEXT)
        self.index()
        self.review("l3")
        self.index()
        before = self.files()
        for line, day in (("l1", "2026-12-14"), ("l3", "2026-12-14"), ("l2", "2026-12-15")):
            self.assertIn("only a person refutes", self.refuse(line, day))
        self.assertEqual(self.files(), before)
        self.assertEqual(self.refuse("l4"), "")
        # Such a verdict that is stored all the same brings the corrected one not back.
        ctx = load_kb_context(str(self.kb), sources="skip")
        self.assertTrue(add_review_verdict(
            ctx.codec, ctx.clock, str(ctx.dump_dir), replace(ctx.pack, only_a_person_refutes=False), faults_of, row_key="node:log.2026-12-15.l2", verdict="refuted", reason="x").ok)
        self.index()
        self.assertEqual(self.state("l1")[0], "log.2026-12-15.l2")
        self.review("l2", "refuted", "2026-12-15")
        self.index()
        self.assertEqual(self.state("l1")[0], None)

    def test_nobody_writes_it_by_hand(self) -> None:
        self.write("## 교훈\n- [shop] 하나 -> 가 (corrected_by: ^l2, by: person) ^l1\n")
        self.assertIn("no key 'corrected_by'", self.index(5))


OLD = """# 2026-12-14

## 교훈
- [shop] 하루 짧았다 -> 하루를 더한다 (when: 날짜 계산을 고칠 때, files: src/refund.py, by: person) ^l1
- [shop] 시험이 느렸다 -> 필요한 것만 돌린다 (by: person) ^l3
- [library] 표가 깨졌다 -> 먼저 그려 본다 (files: web/table.tsx, by: agent) ^l4
- [library] 같은 이름의 파일을 고쳤다 -> 폴더를 확인한다 (files: lib/refund.py, by: person) ^l5
"""
NEW = """# 2026-12-15

## 교훈
- [shop] 더해도 틀렸다 -> 공휴일 표를 읽는다 (corrects: ^l1, by: person) ^l2
- [library] 그려도 몰랐다 -> 좁은 화면도 본다 (corrects: ^l5, by: agent) ^l6

## 한 일
- [shop] 환불 하루 계산을 고침 (files: src/refund.py, by: person) ^a1
"""


class TestFound(LessonCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch.object(SystemClock, "now", lambda _: NOW))
        self.write(OLD)
        self.write(NEW, NEXT)
        self.index()

    def asked(self, *args: str, expected: int = 0) -> str:
        code, out = self.call(log, "lessons", *args, "--kb", str(self.kb))
        self.assertEqual(code, expected, out)
        return out

    def ids(self, *args: str) -> list[str]:
        return [line.split("`")[3].rpartition(".")[2] for line in self.asked(*args).splitlines() if line.startswith("- ")]

    def test_by_file_project_and_words(self) -> None:
        for args, expected in (
            (("--files", "src/refund.py", "--project", "shop"), ["l2"]),  # the one that holds in place of l1
            (("--files", "/home/me/shop/src/refund.py"), ["l2"]),
            (("--files", "refund.py"), ["l2", "l5"]),  # the shorter name fits both
            (("--files", "table.tsx,other.py"), ["l4"]),
            (("--files", "fund.py"), []),
            (("--project", "library"), ["l5", "l4"]),
            (("하루",), ["l2"]),
            (("필요한", "--project", "library"), []),
        ):
            with self.subTest(args=args):
                self.assertEqual(sorted(self.ids(*args)), sorted(expected))

    def test_the_corrected_one_stands_below_the_one_that_holds(self) -> None:
        out = self.asked("--files", "src/refund.py", "--project", "shop")
        lines = out.splitlines()
        self.assertEqual(lines[0], "- 공휴일 표를 읽는다 `[tool-checked]` `log.2026-12-15.l2` (2026-12-15.md:4)")
        self.assertIn("  바로잡기 전: 하루를 더한다 `log.2026-12-14.l1`", lines)

    def test_a_proposal_of_a_model_does_not_take_its_place(self) -> None:
        out = self.asked("--files", "lib/refund.py", "--project", "library")
        self.assertIn("- 폴더를 확인한다 `[tool-checked]` `log.2026-12-14.l5`", out)
        self.assertIn("  고치자는 제안, 미확인: 좁은 화면도 본다 `log.2026-12-15.l6`", out)

    def test_what_nobody_confirmed_says_so(self) -> None:
        self.assertIn("[heuristic:미확인]", self.asked("--files", "table.tsx"))

    def test_it_stays_short_and_says_what_it_left_out(self) -> None:
        self.write("## 교훈\n" + "".join(f"- [big] 일 {n} -> 다음 {n} (by: person) ^b{n}\n" for n in range(10, 20)), "2026-12-16.md")
        self.index()
        out = self.asked("--project", "big")
        self.assertEqual(len(self.ids("--project", "big")), 3)
        self.assertIn("7 more", out)
        self.assertLess(len(out.encode()), 1200)
        self.assertEqual(len(self.ids("--project", "big", "--limit", "20")), 10)

    def test_nothing_fits_or_nothing_was_asked(self) -> None:
        self.assertEqual(self.asked("--files", "none.py").strip(), "no lesson fits")
        self.assertIn("--files", self.asked(expected=1))

    def test_a_refuted_or_changed_one_is_not_shown(self) -> None:
        self.review("l3", "refuted")
        self.assertEqual(self.ids("시험이"), [])
        self.write(OLD.replace("먼저 그려 본다", "늘 그려 본다"))
        out = self.asked("--files", "table.tsx")
        self.assertIn("no lesson fits", out)
        self.assertIn("log.2026-12-14.l4", out)  # named, without what it said

    def test_it_writes_nothing(self) -> None:
        before = {k: v for k, v in self.files().items() if k.startswith(("log", "dumps"))}
        self.asked("하루", "--files", "refund.py")
        self.assertEqual({k: v for k, v in self.files().items() if k.startswith(("log", "dumps"))}, before)

    def test_add_names_the_lessons_of_its_files(self) -> None:
        code, out = self.call(log, "add", "done", "[shop] 고침 (files: src/refund.py)", "--kb", str(self.kb))
        self.assertEqual(code, 0, out)
        self.assertIn("공휴일 표를 읽는다", out)
        code, out = self.call(log, "add", "done", "[shop] 다른 일", "--kb", str(self.kb))
        self.assertEqual(code, 0, out)
        self.assertNotIn("다음", out)
        self.assertNotIn("교훈", out)

    def test_progressive_index_and_clusters(self) -> None:
        self.write(
            "## 교훈\n"
            + "".join(f"- [big] 일 {n} -> 다음 {n} (files: src/big.py, by: person) ^p{n}\n" for n in range(10, 28)),
            "2026-12-16.md",
        )
        self.index()
        out = self.asked("--project", "big")
        self.assertIn("15 more: --limit 18", out)
        index_lines = [line for line in out.splitlines() if line.startswith("  - [big: src/big.py]")]
        self.assertEqual(len(index_lines), 15)

        cluster_out = self.asked("--clusters")
        self.assertIn("- file:src/big.py: 18 lessons", cluster_out)
        self.assertIn("- project:big: 18 lessons", cluster_out)
        self.assertIn("candidate to graduate", cluster_out)

    def test_mixed_file_and_word_bucket_keeps_a_word_match(self) -> None:
        from kagkit.domain.log_lessons import Lessons, fitting

        facts = {f"f{i}": {"id": f"f{i}"} for i in range(4)} | {"w1": {"id": "w1"}}
        attrs = {
            f"f{i}": {"project": "shop", "files": "src/pay.py", "day": f"2026-12-1{i}"} for i in range(4)
        } | {"w1": {"project": "shop", "files": "src/other.py", "day": "2026-12-19"}}
        lessons = Lessons(facts=facts, attrs=attrs, proposed={})
        chosen = fitting(lessons, files=["src/pay.py"], found=["w1"], limit=3)
        self.assertIn("w1", chosen[:3])
        self.assertEqual(len(chosen[:3]), 3)


if __name__ == "__main__":
    unittest.main()
