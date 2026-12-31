"""`gye log ask` and `report`: the questions of a day's work, and no sentence without a line of the log."""

from __future__ import annotations

import json
import unittest
from datetime import datetime, timezone
from unittest import mock

from gungye_wiki.adapters.clock import SystemClock
from scripts import log
from tests.test_log_index import DAY, LogCase
from tests.test_log_write import Terminal

NOW = datetime(2026, 12, 23, 3, 0, tzinfo=timezone.utc)  # a Wednesday
OLD = """# 2026-12-14

## 한 일
- [shop] 환불 기한 계산을 고침 (result: 시험 12개 통과, by: person) ^a1
- [library] 연체료 표를 옮김 (by: agent) ^a2

## 결정
- [shop] 환불 기한은 5일로 한다 (why: 처음 정한 값, by: person) ^d1

## 미룬 일
- [library] 연체 알림 문구 다듬기 (due: 2026-12-25, by: person) ^t1
- [shop] 영수증 글꼴 바꾸기 (due: 2026-12-30, by: person) ^t2
- [shop] 배송비 표 확인 (due: 2026-12-21, by: person) ^t3

## 답 대기
- [shop] 부분 환불도 받나? (whom: 운영 담당, by: person) ^w1
- [shop] 해외 배송도 하나? (whom: 운영 담당, by: person) ^w2

## 교훈
- [shop] 공휴일을 빼지 않아 하루 짧았다 -> 공휴일이 든 주로 먼저 시험한다 (from: ^a1, by: person) ^l1
"""
NEW = """# 2026-12-17

## 한 일
- [shop] 해외 배송은 하지 않는다는 답을 받음 (ends: ^w2, by: person) ^a3

## 결정
- [shop] 환불 기한은 7일로 한다 (why: 5일은 짧다는 문의가 많음, replaces: ^d1, by: person) ^d2
- [library] 연체료를 언제 바꿀까? (state: open, owner: 관장, default: 그대로 둔다, by: person) ^d3
"""


class AskCase(LogCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch.object(SystemClock, "now", lambda _: NOW))
        self.enterContext(mock.patch.dict("os.environ", {"TZ": "UTC"}))
        (self.kb / "kb.toml").write_text(
            (self.kb / "kb.toml").read_text(encoding="utf-8").replace("[kb]\n", '[kb]\ntimezone = "+00:00"\n', 1), encoding="utf-8")
        self.write(OLD)
        self.write(NEW, "2026-12-17.md")
        self.index()

    def said(self, verb: str, *args: str, expected: int = 0) -> str:
        code, out = self.call(log, verb, *args, "--kb", str(self.kb))
        self.assertEqual(code, expected, out)
        return out

    def found(self, *args: str) -> list[str]:
        out = self.said("ask", *args, "--json")
        packet = json.JSONDecoder().raw_decode(out, out.index("{"))[0]
        return [f["id"].rpartition(".")[2] for f in packet["facts"] if f["id"].startswith("log.")]


class TestAsk(AskCase):
    def test_the_questions_of_the_design(self) -> None:
        for args, expected in (
            (("--type", "done", "--project", "shop", "--when", "last-week"), {"a1", "a3"}),
            (("--type", "한 일", "--when", "2026-12-14"), {"a1", "a2"}),
            (("--type", "waiting", "--open"), {"w1"}),
            (("--type", "답 대기"), {"w1", "w2"}),
            (("--open", "--project", "shop"), {"t2", "t3", "w1"}),
            (("--type", "decision", "--open"), {"d3"}),
            (("--type", "lesson", "--project", "shop"), {"l1"}),
            (("--since", "7d", "--until", "2026-12-17"), {"a3", "d2", "d3"}),
            (("--when", "7d"), {"a3", "d2", "d3"}),
            (("--when", "this-week"), set()),
        ):
            with self.subTest(args=args):
                self.assertEqual(set(self.found(*args)), expected)

    def test_a_lesson_comes_only_when_lessons_are_asked_for(self) -> None:
        for args in (("하루 짧았다",), ("--when", "2026-12-14"), ("--project", "shop"), ("--project", "shop", "--when", "2026-12-14")):
            with self.subTest(args=args):
                self.assertNotIn("l1", self.found(*args))
                self.assertEqual(self.found(*args, "--type", "lesson"), ["l1"])
        self.assertEqual(set(self.found("--project", "shop", "--when", "2026-12-14")), {"a1", "d1", "t2", "t3", "w1", "w2"})

    def test_words_bring_the_lines_that_hold_them_and_not_the_whole_project(self) -> None:
        for args, expected in (
            (("환불 기한",), {"a1", "d1", "d2"}), (("환불 기한", "--type", "decision"), {"d1", "d2"}), (("영수증 글꼴", "--open"), {"t2"}),
            (("환불 기한", "--project", "library"), set()), (("환불 기한", "--when", "2026-12-17"), {"d2"}),
        ):
            with self.subTest(args=args):
                self.assertEqual(set(self.found(*args)), expected)
        self.assertEqual(len(self.found("환불 기한", "--limit", "1")), 1)
        self.assertNotIn(" more: ", self.said("ask", "환불 기한"))
        self.write("## 한 일\n" + "".join(f"- [library] 표지 {n}번 바꿈 (by: person) ^c{n:03}\n" for n in range(14)), "2026-12-18.md")
        self.index()
        out = self.said("ask", "표지")
        self.assertEqual(out.count("| `log.2026-12-18.c"), 10, out)
        self.assertIn("\n4 more: --limit 14\n", out)
        self.assertNotIn("뺀 것", out)  # one count, not two that differ
        self.assertNotIn(" more: ", self.said("ask", "표지", "--limit", "14"))
        out = self.said("ask", "표지", "--json")
        packet = json.JSONDecoder().raw_decode(out, out.index("{"))[0]
        self.assertEqual((len(packet["facts"]), packet["left_out"]), (10, 4))
        out = self.said("ask", "표지", "--json", "--limit", "3")
        self.assertEqual(json.JSONDecoder().raw_decode(out, out.index("{"))[0]["left_out"], 11)
        self.assertIn("--limit gives more", self.said("ask", "환불", "--after", "log.2026-12-14.a1", expected=1))

    def test_due_within_looks_ahead_and_shows_what_is_overdue(self) -> None:
        self.assertEqual(self.found("--due-within", "3"), ["t3", "t1"])
        self.assertEqual(self.found("--due-within", "7"), ["t3", "t1", "t2"])
        self.assertEqual(self.found("--due-within", "0"), ["t3"])

    def test_open_says_what_it_leaves_out(self) -> None:
        self.write("## 한 일\n- [shop] 다 바꿨다고 함 (ends: ^t2, by: agent) ^z1\n- [library] 다 했음 (ends: ^t1, by: person) ^z2\n", "2026-12-18.md")
        self.index()
        out = self.said("ask", "--open")
        self.assertIn("1 open decision(s) are not in this answer (^d3): ", out)
        self.assertIn("confirmed and are not in this answer (^t2): ", out)
        self.assertEqual(set(self.found("--open")), {"t3", "w1"})
        self.assertIn("(^t2): ", self.said("ask", "--due-within", "7"))
        self.assertIn("(^d3): ", self.said("ask", "--type", "decision,todo", "--open", "--project", "library"))
        out = self.said("ask", "--type", "todo", "--open", "--project", "library")
        self.assertNotIn("not in this answer", out)
        self.assertNotIn("not in this answer", self.said("ask", "--type", "decision", "--open"))
        with mock.patch("sys.stdin", Terminal("t2\n")):
            self.said("confirm", "t2")  # the command that the answer names
        self.assertNotIn("(^t2): ", self.said("ask", "--open"))
        self.assertEqual(self.nodes()["t2"]["status"], "ended")

    def test_a_decision_of_a_person_holds_until_a_person_confirms_the_next(self) -> None:
        self.write("## 결정\n- [shop] 환불 기한은 3일로 한다 (replaces: ^d2, by: agent) ^z1\n- [shop] 표는 하나로 한다 (by: agent) ^z2\n- [shop] 표는 둘로 한다 (replaces: ^z2, by: agent) ^z3\n", "2026-12-18.md")
        self.index()
        valid = lambda: set(self.found("--type", "decision", "--project", "shop"))
        ties = lambda: {(e["src"][-2:], e["dst"][-2:]) for e in self.rows().table("edge") if e["rel"] == "replaces"}
        self.assertEqual(ties(), {("d2", "d1"), ("z3", "z2")})
        self.assertIn("says that it replaces ^d2", self.said("ask", "--type", "decision", "--when", "2026-12-18"))
        self.assertLessEqual({"d2", "z1"}, valid())
        with mock.patch("sys.stdin", Terminal("z1\n")):
            self.said("confirm", "z1")
        self.assertEqual(ties(), {("d2", "d1"), ("z3", "z2"), ("z1", "d2")})
        self.assertEqual(self.nodes()["z1"]["confidence"], "confirmed")
        before = self.files()
        self.index()
        self.assertEqual({k: v for k, v in self.files().items() if "cache" not in k}, {k: v for k, v in before.items() if "cache" not in k})

    def test_the_decision_in_force_comes_before_the_one_it_replaced(self) -> None:
        found = self.found("환불 기한", "--type", "decision")
        self.assertLess(found.index("d2"), found.index("d1"))

    def test_each_answer_names_the_kb_the_line_and_the_grade(self) -> None:
        out = self.said("ask", "--when", "2026-12-14", "--type", "done")
        self.assertIn("KB: ", out.splitlines()[0])
        self.assertIn("2026-12-14.md#2026-12-14 > 한 일:4", out)
        self.assertIn("[tool-checked]", out)
        self.assertIn("미확인", out)
        self.assertIn("# Gungye Wiki 응답\n", out)
        self.assertNotIn("# Gungye Wiki 응답: \n", out)
        self.assertFalse(out.strip().splitlines()[-1].startswith("Gungye Wiki "), out)

    def test_empty_ask_prints_project_and_lesson_hints(self) -> None:
        out = self.said("ask", "--project", "unknown")
        self.assertIn("recorded projects: library, shop", out)
        out = self.said("ask", "--when", "2026-12-14", "--project", "shop", "공휴일을")
        self.assertIn("1 lesson(s) match these filters; add --type lesson", out)

    def test_as_commands_for_rewrites_hints_outside_clone(self) -> None:
        from gungye_wiki.adapters import program

        sample = "run uv run scripts/delete.py node:x and uv run --extra map scripts/map.py or answer.py --place 'a:b:1'"
        with mock.patch.object(program, "kind_of", return_value="plugin"):
            got = program.as_commands_for(self.tmp, sample)
        self.assertEqual(got, "run gye delete node:x and gye map or gye answer --place 'a:b:1'")
        with mock.patch.object(program, "kind_of", return_value="clone"):
            self.assertEqual(program.as_commands_for(self.tmp, sample), sample)

    def test_asking_writes_nothing_and_says_what_is_not_in_yet(self) -> None:
        self.write(OLD + "\n## 한 일\n- [shop] 새 줄\n- 프로젝트 없음\n")
        before = self.files()
        for args in (("ask", "--type", "done"), ("report", "--day", "2026-12-14")):
            out = self.said(*args)
            self.assertIn("2 line(s) are not in this answer yet (2026-12-14.md:23, 2026-12-14.md:24)", out)
        self.assertEqual({k: v for k, v in self.files().items() if k.startswith(("log", "dumps"))}, {
            k: v for k, v in before.items() if k.startswith(("log", "dumps"))})

    def test_nothing_asked_for(self) -> None:
        self.said("ask", expected=1)
        for args in (("--type", "nope"), ("--due-within", "-1"), ("--when", "someday")):
            with self.subTest(args=args):
                try:
                    code, _ = self.call(log, "ask", *args, "--kb", str(self.kb))
                except SystemExit as stopped:
                    code = stopped.code
                self.assertEqual(code, 2)


class TestReport(AskCase):
    def test_a_day_by_project_with_grade_and_place(self) -> None:
        out = self.said("report", "--day", "2026-12-14")
        self.assertLess(out.index("## library"), out.index("## shop"))
        self.assertRegex(out, r"\| 한 일 \| 2026-12-14 \| `\[tool-checked\]` \| `log\.2026-12-14\.a1` \| `2026-12-14\.md:4` \(`sha:[0-9a-f]+`\) \| 환불 기한 계산을 고침")
        self.assertRegex(out, r"`\[heuristic:미확인\]` \| `log\.2026-12-14\.a2`")
        for text in ("[대체됨: log.2026-12-17.d2]", "[끝남: 2026-12-17]", "[마감: 2026-12-25]"):
            self.assertIn(text, out)
        self.assertNotIn("log.2026-12-17.a3", out)
        self.assertNotIn("기록 없음", out)

    def test_a_week_names_the_days_without_records(self) -> None:
        out = self.said("report", "--week", "last")
        self.assertIn("# 작업 일지: 2026-12-14 ~ 2026-12-20", out)
        self.assertIn("[미정]", out)
        self.assertIn("기록 없음: 2026-12-15, 2026-12-16, 2026-12-18, 2026-12-19, 2026-12-20", out)
        self.assertEqual(self.said("report", "--week", "2026-12-16"), out)
        self.assertIn("기록 없음: 2026-12-21, 2026-12-22, 2026-12-23\n", self.said("report", "--week", "this"))  # not the days to come
        self.assertIn("기록 없음: 2026-12-23", self.said("report"))
        self.said("report", "--day", "2026-12-24", expected=1)

    def test_a_line_that_changed_is_apart(self) -> None:
        self.write(OLD.replace("고침 (result", "다시 고침 (result"))
        out = self.said("report", "--day", "2026-12-14")
        apart = out.index("적은 뒤에 줄이 바뀌거나")
        self.assertGreater(out.index("`log.2026-12-14.a1`"), apart)

    def test_more_lines_than_one_answer_holds(self) -> None:
        self.write("## 한 일\n" + "".join(f"- [shop] 일 {n} (by: person) ^m{n:03}\n" for n in range(205)), "2026-12-18.md")
        self.index()
        out = self.said("report", "--day", "2026-12-18")
        self.assertEqual(out.count("| 한 일 |"), 205)

    def check(self, text: str, expected: int, *period: str) -> str:
        file = self.tmp / "reply.md"
        file.write_text(text, encoding="utf-8")
        return self.said("report", *(period or ("--day", "2026-12-14")), "--check", str(file), expected=expected)

    def test_the_report_passes_its_own_check(self) -> None:
        for period in (("--day", "2026-12-14"), ("--week", "last"), ("--day", "2026-12-15")):
            with self.subTest(period=period):
                self.check(self.said("report", *period), 0, *period)

    def test_a_text_passes_only_when_each_line_is_cited(self) -> None:
        good = self.said("report", "--day", "2026-12-14")
        pin = good[good.index("`sha:") + 1:].split("`")[0]
        fine = f"# 월요일\n\n- 환불 계산을 고쳤다. log.2026-12-14.a1 [tool-checked] 2026-12-14.md:4 {pin}\n- 연체료 표를 옮겼다. log.2026-12-14.a2 미확인\n"
        self.check(fine, 0)
        for more, said in (
            ("- 배포도 끝냈다.\n", "names no line of the log"),
            ("모두 잘 됐다.\n", "names no line of the log"),
            ("- 답을 받았다. log.2026-12-17.a3\n", "not in this report"),
            ("- 없는 일. log.2026-12-14.zz9\n", "not in this report"),
            ("- 표를 옮겼다. log.2026-12-14.a2\n", "nobody confirmed"),
            ("- 표를 옮겼다. log.2026-12-14.a2 [confirmed:person] 미확인\n", "better grade"),
            ("- 5일로 정했다. log.2026-12-14.d1\n", "replaced"),
            ("- 7일로 정했다. log.2026-12-17.d2\n", "not in this report"),  # named by d1, and no evidence by itself
            ("기록 없음\n", "there are records"),
            ("기록 없음: 2026-12-14\n", "has records"),
        ):
            with self.subTest(more=more):
                self.assertIn(said, self.check(fine + more, 1))
        self.check("", 1)
        self.check("기록 없음: 2026-12-15\n", 0, "--day", "2026-12-15")


if __name__ == "__main__":
    unittest.main()
