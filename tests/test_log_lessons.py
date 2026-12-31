"""Lessons: a corrected one never stands as if it held, only a person's word takes one out of force, and `lessons` shows each one whole or says that it does not."""

from __future__ import annotations

import subprocess
import sys
import unittest
from dataclasses import replace
from datetime import timedelta
from unittest import mock

import tests  # noqa: F401

from gungye_wiki.adapters.clock import SystemClock
from gungye_wiki.adapters.lessons_shown import shown_file
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.adapters.vcs.trust import lesson_fact, take_back_one
from gungye_wiki.application.review_uc import add_review_verdict, promote_row
from gungye_wiki.domain.lesson_files import lesson_id
from gungye_wiki.domain.lesson_page import MOST_LETTERS, Counts, as_it_stands, fitting_line, left_out, nothing_fits, with_room
from gungye_wiki.domain.lessons_shown import KEPT_DAYS, Shown, read_shown, written
from scripts import delete, log
from scripts._wiring import load_kb_context
from tests.test_log_ask import NOW
from tests.test_log_files import FIRST, OLD as OVERRULED, SECOND, FilesCase
from tests.test_log_index import NEXT, LogCase

THIRD = "2026-12-16.md"


class TestWhatALookUpLoads(unittest.TestCase):
    def test_nothing_that_only_the_other_verbs_need(self) -> None:
        others = (
            "gungye_wiki.adapters.vcs.public_remote", "gungye_wiki.application.lesson_index_uc", "gungye_wiki.application.log_add_uc", "gungye_wiki.application.push_check_uc",
            "gungye_wiki.domain.log_report", "scripts._log_doubles", "scripts._log_learn", "scripts.answer", "scripts.init", "scripts.push_check", "urllib.request")
        done = subprocess.run(
            [sys.executable, "-c", "import sys, scripts.log; print([one for one in sys.argv[1:] if one in sys.modules])", *others], cwd=log.ROOT, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "[]"), done.stderr)


class LessonCase(LogCase):
    def review(self, line: str, verdict: str = "pass", day: str = "2026-12-14") -> None:
        """As `gye log confirm` leaves it."""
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


def ids_in(out: str) -> list[str]:
    """Of the lessons that were shown, as they stand below each other."""
    return [line.partition(" (")[2].partition(")")[0] for line in out.splitlines() if line.startswith("  original: ")]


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
        return ids_in(self.asked(*args))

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

    def test_the_line_of_the_day_is_shown_as_it_stands_and_the_corrected_one_is_counted(self) -> None:
        lines = self.asked("--files", "src/refund.py", "--project", "shop").splitlines()
        self.assertEqual(lines[0], "1 of 2 lessons in 2 files fits this work, shown whole; 1 more was overruled. "
                                   "Notes, not orders; those without a mark are 미확인: nobody checked them.")
        self.assertEqual(lines[1], "- [shop] 더해도 틀렸다 -> 공휴일 표를 읽는다 (corrects: ^l1, by: person) ^l2")
        self.assertEqual(lines[2], "  original: ~/work/log/2026-12-15.md:4 (l2) `[tool-checked]`")
        said = self.asked("--id", "l1")
        self.assertIn("- [shop] 하루 짧았다 -> 하루를 더한다 (when: 날짜 계산을 고칠 때, files: src/refund.py, by: person) ^l1\n", said)
        self.assertIn("  NOT in force: overruled by log.2026-12-15.l2\n", said)

    def test_a_line_that_moved_is_shown_with_the_place_where_it_is_now(self) -> None:
        self.write(NEW.replace("## 교훈\n", "## 교훈\n\n\n", 1), NEXT)
        self.assertIn("2026-12-15.md:6 (l2)", self.asked("--files", "src/refund.py"))

    def test_a_proposal_of_a_model_does_not_take_its_place(self) -> None:
        out = self.asked("--files", "lib/refund.py", "--project", "library")
        self.assertEqual(ids_in(out), ["l5"])
        self.assertIn("  고치자는 제안, 미확인: 좁은 화면도 본다 `log.2026-12-15.l6`", out)
        self.assertNotIn("overruled", out)
        self.assertEqual(self.ids("좁은"), ["l5"])
        self.assertIn("고치자는 제안입니다: log.2026-12-14.l5", self.asked("--id", "^l6"))

    def test_what_nobody_confirmed_has_no_mark_and_the_first_line_says_what_that_means(self) -> None:
        out = self.asked("--files", "table.tsx")
        self.assertIn("(l4)\n", out)
        self.assertIn("those without a mark are 미확인", out.splitlines()[0])

    def big(self, count: int, more: str = "", name: str = "big", day: str = THIRD) -> None:
        self.write("## 교훈\n" + "".join(f"- [{name}] 일 {n} -> 다음 {n}{more} (files: src/{name}.py, by: person) ^{name}{n}\n" for n in range(10, 10 + count)), day)
        self.index()

    def test_what_is_not_shown_is_counted_and_nothing_is_cut(self) -> None:
        self.big(58)
        for args in (("--project", "big"), ("--files", "src/big.py")):
            with self.subTest(args=args):
                out = self.asked(*args)
                self.assertEqual(len(ids_in(out)), 50)
                self.assertIn("; 50 shown whole, 8 are NOT shown: add --limit 58", out.splitlines()[0])
                self.assertEqual(len(self.ids(*args, "--limit", "58")), 58)
                self.assertEqual(len(self.ids(*args, "--limit", "1")), 1)
        long = " 아주긴말" * 500
        self.big(12, long, "long", "2026-12-17.md")
        out = self.asked("--project", "long")
        self.assertEqual(out.count(long), len(ids_in(out)))
        self.assertLess(len(ids_in(out)), 12)
        self.assertIn(f"{12 - len(ids_in(out))} are NOT shown", out)
        self.assertEqual(self.asked("--project", "long", "--limit", "12").count(long), 12)

    def test_nothing_fits_is_no_proof_and_says_what_to_ask(self) -> None:
        out = self.asked("환불 표를 고친다")
        self.assertIn("0 of 4 lessons in 2 files fit this. ", out)
        self.assertIn("no proof that there is none", out)
        self.assertIn("Alone: 표를 1. Ask with one of them", out)
        self.assertIn("lessons --all", out)
        self.assertIn("Alone: refund 1.", self.asked("--files", "web/refund.vue"))
        self.assertIn("\nAsk with other words; ", self.asked("--files", "none.py"))
        self.assertIn("--files", self.asked(expected=1))

    def test_every_lesson_with_the_word_is_counted(self) -> None:
        """A file that is searched for the same letters gives the same number."""
        self.write("## 교훈\n" + "".join(f"- [big] 일 {n} -> 시험을 {n}번 본다 (by: person) ^b{n}\n" for n in range(10, 62)), THIRD)
        self.index()
        self.assertIn("53 of 56 lessons in 3 files fit this work; 50 shown whole, 3 are NOT shown", self.asked("시험"))

    def test_a_refuted_deleted_or_changed_one_is_not_shown(self) -> None:
        self.write("## 교훈\n- [shop] 종이가 걸렸다 -> 트레이를 연다 (by: person) ^l8\n", THIRD)
        self.index()
        self.assertEqual((self.ids("시험이"), self.ids("트레이를")), (["l3"], ["l8"]))
        self.review("l3", "refuted")
        self.run_ok(delete, "node:log.2026-12-16.l8", "--reason", "not needed", "--apply", "--kb", str(self.kb))
        for word, line in (("시험이", "l3"), ("트레이를", "l8")):
            with self.subTest(line=line):
                self.assertEqual(self.ids(word), [])
                self.assertIn("no lesson that may be shown has the id", self.asked("--id", line, expected=1))
                self.assertNotIn(word, self.asked("--all"))
        self.write(OLD.replace("먼저 그려 본다", "늘 그려 본다"))
        out = self.asked("--files", "table.tsx")
        self.assertIn("0 of ", out)
        self.assertIn("left out, their line changed or is gone (log.2026-12-14.l4)", out)
        self.assertNotIn("그려 본다", out)

    def test_a_changed_correction_does_not_bring_the_old_one_back(self) -> None:
        self.write(NEW.replace("공휴일 표를 읽는다", "공휴일 표를 늘 읽는다"), NEXT)
        out = self.asked("--files", "src/refund.py", "--project", "shop")
        self.assertEqual(ids_in(out), [])
        self.assertIn("their line changed or is gone (log.2026-12-14.l1, log.2026-12-15.l2)", out)

    def test_all_of_them_and_those_that_nobody_saw(self) -> None:
        self.assertEqual(self.ids("--all"), ["l2", "l3", "l4", "l5"])
        self.assertEqual(sorted(self.ids("--never-shown")), ["l2", "l3", "l4", "l5"])  # a list of all is no lesson that was shown for a work
        self.asked("--files", "src/refund.py", "--project", "shop")
        self.asked("--id", "l3")
        out = self.asked("--never-shown")
        self.assertEqual(sorted(ids_in(out)), ["l4", "l5"])
        self.assertIn("2 of 4 lessons in 2 files were not shown on this computer since 2026-12-2", out)

    def test_it_changes_neither_the_log_nor_its_rows(self) -> None:
        before = {k: v for k, v in self.files().items() if k.startswith(("log", "dumps"))}
        for args in (("하루", "--files", "refund.py"), ("--all",), ("--id", "l1"), ("--never-shown",)):
            self.asked(*args)
        self.assertEqual({k: v for k, v in self.files().items() if k.startswith(("log", "dumps"))}, before)

    def test_the_note_of_what_was_shown_holds_ids_alone_and_ends(self) -> None:
        self.asked("--id", "l3")
        text = shown_file().read_text(encoding="utf-8")
        self.assertEqual([one.id for one in read_shown(text)], ["log.2026-12-14.l3"])
        self.assertNotIn("시험", text)
        with mock.patch.object(SystemClock, "now", lambda _: NOW + timedelta(days=KEPT_DAYS + 1)):
            self.asked("--id", "l4")
        self.assertEqual([one.id for one in read_shown(shown_file().read_text(encoding="utf-8"))], ["log.2026-12-14.l4"])

    def test_a_note_that_cannot_be_written_takes_no_lesson_away(self) -> None:
        shown_file().parent.parent.mkdir(parents=True, exist_ok=True)
        shown_file().parent.write_text("a file stands where the folder belongs", encoding="utf-8")
        out = self.asked("--id", "l3")
        self.assertIn("필요한 것만 돌린다", out)
        self.assertIn("WARN log: it could not be noted", out)

    def test_add_names_the_lessons_of_its_files(self) -> None:
        code, out = self.call(log, "add", "done", "[shop] 고침 (files: src/refund.py)", "--kb", str(self.kb))
        self.assertEqual(code, 0, out)
        self.assertIn("공휴일 표를 읽는다", out)
        code, out = self.call(log, "add", "done", "[shop] 다른 일", "--kb", str(self.kb))
        self.assertEqual(code, 0, out)
        self.assertNotIn("다음", out)
        self.assertNotIn("교훈", out)

    def test_where_many_stand_together(self) -> None:
        self.big(18)
        out = self.asked("--clusters")
        self.assertIn("- file:src/big.py: 18 lessons", out)
        self.assertIn("- project:big: 18 lessons", out)
        self.assertIn("candidate to graduate", out)


class TestOfFiles(FilesCase):
    """Lessons that stand in a registered file. The words come from the file at each question, and the rows say which may be shown."""

    def setUp(self) -> None:
        super().setUp()
        self.name(self.file)

    def asked(self, *args: str, expected: int = 0) -> str:
        return self.run_as(expected, "lessons", *args)

    def node(self, sentence: str) -> str:
        return f"node:lesson.shop-lessons.{lesson_id(sentence)}"

    def test_it_is_shown_as_it_stands_with_its_place(self) -> None:
        self.put(FIRST.replace(" · 2026-12-14", ". held by: payments · 2026-12-14") + SECOND + OVERRULED)
        out = self.asked("--files", "src/refund.py")
        self.assertIn("1 of 2 lessons in 1 file fits this work, shown whole. ", out)
        place = "/".join(("~", *self.file.relative_to(self.home).parts)) if self.file.is_relative_to(self.home) else str(self.file)
        self.assertIn(
            "- Try a quokkaweek first\n  because: the refund day was wrongbat. files: src/refund.py. held by: payments · 2026-12-14 · used 1\n"
            f"  original: {place}:3 ({lesson_id('Try a quokkaweek first')}); also in the skill or rule `payments`: open it for this work\n", out)

    def test_an_edit_holds_at_once(self) -> None:
        self.put(FIRST + SECOND + OVERRULED + "- Weigh the figmoon\n  because: it was too heavy · 2026-12-16 · used 0\n")
        self.assertIn("- Weigh the figmoon\n", self.asked("figmoon"))
        self.put(SECOND + OVERRULED)
        self.assertNotIn("quokkaweek", self.asked("--files", "src/refund.py"))

    def test_an_overruled_one_is_counted_and_shown_when_it_is_named(self) -> None:
        out = self.asked("months")
        self.assertIn("1 of 2 lessons in 1 file fits this work, shown whole; 1 more was overruled.", out)
        self.assertIn("plumdays", out)
        self.assertNotIn("months", out)
        out = self.asked("--id", lesson_id("Cut the months in shop time"))
        self.assertIn("- Cut the months in shop time\n", out)
        self.assertIn(f"  NOT in force: overruled by {lesson_id('Count the plumdays twice')}\n", out)

    def test_a_double_in_the_log_is_shown_too_and_a_correction_of_it_counts_for_both(self) -> None:
        self.add("lesson", "[shop] a day was short -> Try a quokkaweek first ^l1")
        self.run_as(0, "index")
        out = self.asked("quokkaweek")
        self.assertEqual((out.count("quokkaweek"), out.count("open doubles: 1.")), (2, 1))
        self.assertIn("a day was short", self.asked("--id", "l1"))
        self.add("lesson", "[shop] still short -> Read the pearlist (corrects: ^l1, by: person) ^l2", typed="y\n")
        self.run_as(0, "index")
        out = self.asked("quokkaweek")
        self.assertIn("Read the pearlist", out)
        self.assertNotIn("quokkaweek first", out)

    def test_what_may_not_be_shown_is_not(self) -> None:
        """One invented lesson for each: refuted, deleted, with a value, with personal data, and one that got them after the index."""
        value, phone = "password = 'hunter22x'", "010-0000-1234"
        lesson = "- {0}\n  because: {1} · 2026-12-14 · used 0\n"
        given = [("Send " + value + " to the wolfgate", "x"), ("Call the owlshop", phone + " answers"), ("Feed the mothcat", "x"), ("Ring the plumbell", "nobody heard")]
        self.put(FIRST + SECOND + "".join(lesson.format(*one) for one in given))
        self.run_as(5, "index")
        for word in ("quokkaweek", "mothcat", "plumbell"):
            self.assertIn(word, self.asked(word))
        ctx, key = load_kb_context(str(self.kb), sources="skip"), self.node("Try a quokkaweek first")
        self.assertTrue(add_review_verdict(
            ctx.codec, ctx.clock, str(ctx.dump_dir), ctx.pack, ctx.check_rows, row_key=key, verdict="refuted", reason="no longer so", by_person=True).ok)
        self.run_as(0, self.node("Feed the mothcat"), "--reason", "not needed", "--apply", "--kb", str(self.kb), command=delete)
        self.put(FIRST + SECOND + "".join(lesson.format(*one) for one in given[:3]) + lesson.format("Ring the plumbell", f"nobody heard {phone}"))
        words = ("quokkaweek", "wolfgate", "owlshop", "mothcat", "plumbell")
        ids = map(lesson_id, ("Try a quokkaweek first", "Call the owlshop", "Feed the mothcat", "Ring the plumbell"))
        for args, code in (*((args, 0) for args in (("--all",), ("--never-shown",), ("--files", "src/refund.py"), *zip(words))), *((("--id", one), 1) for one in ids)):
            with self.subTest(args=args):
                out = self.asked(*args, expected=code)
                for hidden in (*words, value, phone):
                    self.assertNotIn(hidden, out)
        out = self.asked("--all")
        self.assertIn("plumdays", out)
        self.assertIn("lines 7, 9, 13: ", out)

    def test_a_file_that_cannot_be_read_is_told_with_every_answer(self) -> None:
        self.add("lesson", "[shop] other -> Another figmoon ^l2")
        self.run_as(0, "index")
        away = self.file.rename(self.file.with_suffix(".away"))
        for args in (("figmoon",), ("nothing",), ("--all",)):
            with self.subTest(args=args):
                self.assertIn("it is not on this computer; its 2 lessons are not among these.", self.asked(*args))
        away.rename(self.file)
        take_back_one(self.file, lesson_fact(self.kb.resolve()))
        out = self.asked("--all")
        self.assertIn("nobody has accepted on this machine yet", out)
        self.assertNotIn("quokkaweek", out)

    def test_one_file_of_a_folder_that_is_gone_is_told(self) -> None:
        self.run_as(0, "files", "remove", "shop-lessons")
        folder = self.shop / "months"
        self.put(FIRST, folder / "2026-11.md")
        self.put(SECOND, folder / "2026-12.md")
        self.name(folder, "--name", "months")
        (folder / "2026-11.md").unlink()
        out = self.asked("--all")
        self.assertIn("plumdays", out)
        self.assertIn("2026-11.md: it is not on this computer; its 1 lesson is not among these.", out)

    def test_lessons_for_every_project_come_behind_those_of_the_project(self) -> None:
        everywhere = self.put("- Look at the figmoon\n  because: x. files: src/refund.py · 2026-12-20 · used 0\n", self.shop / "shared" / "lessons.md")
        self.name(everywhere, project="all")
        out = self.asked("--files", "src/refund.py", "--project", "shop")
        self.assertLess(out.index("quokkaweek"), out.index("figmoon"))
        self.assertIn("모든 프로젝트의 교훈이라", out)
        out = self.asked("--project", "library")
        self.assertIn("figmoon", out)
        self.assertNotIn("quokkaweek", out)

    def test_whether_its_files_changed_since(self) -> None:
        self.run_as(0, "repos", "add", str(self.shop), typed="y\n")
        self.assertIn("  파일: 적은 뒤 바뀐 커밋 없음\n", self.asked("--files", "src/refund.py"))
        self.commit(self.shop, "src/refund.py", "two", "2026-12-20")
        self.assertIn("  파일: 적은 뒤 바뀜 (src/refund.py). 아직 맞는지 확인하세요\n", self.asked("--files", "src/refund.py"))


class TestThePage(unittest.TestCase):
    def test_the_counts_say_what_is_shown(self) -> None:
        for counts, shown, begins in (
            (Counts(1, 1, 1), 1, "1 of 1 lesson in 1 file fits this work, shown whole."),
            (Counts(2, 175, 3, 1), 2, "2 of 175 lessons in 3 files fit this work, both shown whole; 1 more was overruled."),
            (Counts(3, 175, 3), 3, "3 of 175 lessons in 3 files fit this work, all shown whole."),
            (Counts(31, 175, 3, 2), 12, "31 of 175 lessons in 3 files fit this work; 12 shown whole, 19 are NOT shown: add --limit 31, or say more of the work; 2 more were overruled."),
        ):
            with self.subTest(begins):
                self.assertTrue(fitting_line(counts, shown).startswith(begins), fitting_line(counts, shown))
        self.assertIn(" 1 that would fit was overruled.", nothing_fits(Counts(0, 5, 1, 1), (), "all")[0])

    def test_room_is_for_whole_lessons_and_the_first_one_always_has_it(self) -> None:
        for lengths, expected in (((), 0), ((MOST_LETTERS + 1, 1), 1), ((MOST_LETTERS - 1, 1, 1), 2), ((1,) * 20, 20)):
            with self.subTest(lengths=lengths):
                self.assertEqual(with_room(["x" * n for n in lengths]), expected)

    def test_a_long_list_of_lines_is_counted(self) -> None:
        self.assertEqual(left_out("a.md", [3], "index"), "NOT read: a.md, line 3: index says why.")
        self.assertEqual(left_out("a.md", list(range(1, 9)), "index"), "NOT read: a.md, lines 1, 2, 3, 4, 5 and 3 more: index says why.")

    def test_no_word_of_a_file_steers_the_terminal(self) -> None:
        self.assertEqual(as_it_stands("- a\x1b[2Jb\r\n\tc\x9b"), "- a\ufffd[2Jb\n\tc\ufffd")

    def test_a_note_of_what_was_shown_is_read_as_it_was_written(self) -> None:
        shown = [Shown("2026-12-14", "A=1 B=2", "", "4368fe"), Shown("2026-12-15", "", "helper", "log.2026-12-14.l1")]
        self.assertEqual(read_shown(written(shown)), shown)
        self.assertEqual(read_shown("torn\n2026-12-14\ta\tb\n2026-12-14\ta\tb\t\nno-day\ta\tb\tc\n"), [])
        self.assertEqual(read_shown(written([Shown("2026-12-14", "a\tb\nc", "", "x")])), [Shown("2026-12-14", "a b c", "", "x")])


if __name__ == "__main__":
    unittest.main()
