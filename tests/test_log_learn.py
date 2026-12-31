"""`gye log learn`: one call stores a lesson that is found at once, and the prompt hook says when to."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.domain.log_lessons import nearly_the_same
from scripts import delete, log
from tests.test_log_index import ROOT, LogCase

HOOK = ROOT / "agent-src" / "hooks" / "skill_hint.py"
SENTENCES = ROOT / "tests" / "fixtures" / "correction_sentences.tsv"
_spec = importlib.util.spec_from_file_location("skill_hint", HOOK)
assert _spec and _spec.loader
skill_hint = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(skill_hint)

SHORT, TRY, WHEN = "환불 기한이 하루 짧았다", "공휴일이 든 주로 먼저 시험한다", "날짜 계산을 고칠 때"


class TestLearn(LogCase):
    def learn(self, happened: str = SHORT, then: str = TRY, *more: str, project: str = "shop", expected: int = 0) -> str:
        code, out = self.call(log, "learn", happened, then, "--project", project, "--when", WHEN, *more, "--kb", str(self.kb))
        self.assertEqual(code, expected, out)
        return out

    def lessons(self, *asked: str) -> str:
        return self.run_ok(log, "lessons", *asked, "--kb", str(self.kb))

    def test_one_call_and_the_next_task_finds_it_by_file_and_by_word(self) -> None:
        out = self.learn(SHORT, TRY, "--files", "src/refund.py")
        self.assertEqual(out.count("\n"), 1, out)
        line_id = re.search(r"\^(\w+)", out)[1]
        for asked in (("--files", "refund.py"), ("날짜 계산",), ("환불", "--project", "shop")):
            with self.subTest(asked=asked):
                found = self.lessons(*asked)
                self.assertIn(line_id, found)
                self.assertIn(TRY, found)
                self.assertIn("미확인", found)
                self.assertNotIn("WARN", found)
        row = self.nodes()[line_id]
        self.assertEqual((row["by"], row["confidence"], row["applies_when"]), ("agent", "heuristic", WHEN))

    def test_nearly_the_same_is_named_and_not_stored(self) -> None:
        first = re.search(r"\^(\w+)", self.learn())[1]
        before = self.files()
        out = self.learn("환불 기한이 하루가 짧았다", "공휴일이 든 주로 먼저 시험한다.")
        self.assertIn("nothing stored", out)
        self.assertIn(f"^{first}", out)
        self.assertEqual(out.count("\n"), 1, out)
        self.assertEqual(self.files(), before)
        self.learn(project="library")
        self.assertEqual(len([n for n in self.nodes().values() if n["type"] == "lesson"]), 2)

    def test_a_line_that_is_not_indexed_yet_counts_too(self) -> None:
        self.write(f"## 교훈\n- [shop] {SHORT} -> {TRY} (by: person) ^l1\n")
        self.assertIn("^l1", self.learn())

    def test_a_correction_of_the_one_that_is_there_is_stored(self) -> None:
        self.write(f"## 교훈\n- [shop] {SHORT} -> {TRY} (by: person) ^l1\n")
        out = self.learn(SHORT, f"{TRY} 꼭", "--corrects", "l1")
        self.assertIn("stored", out)
        self.assertNotIn("nothing", out)
        self.assertIn("고치자는 제안", self.lessons("--project", "shop"))

    def test_what_was_taken_out_does_not_come_back(self) -> None:
        line_id = re.search(r"\^(\w+)", self.learn())[1]
        key = next(n["id"] for n in self.rows().table("node") if n["id"].endswith(line_id))
        self.run_ok(delete, f"node:{key}", "--reason", "not needed", "--apply", "--kb", str(self.kb))
        out = self.learn()
        self.assertIn("nothing stored", out)
        self.assertIn("taken out", out)
        self.assertIn("0 lessons in 0 files.", self.lessons("--project", "shop"))

    def test_values_and_personal_data_are_refused_and_not_repeated(self) -> None:
        for bad in ("password = 'hunter22x'", "010-2345-6789", "someone@shop.co.kr"):
            for given in ((f"{bad} 로 보냈다", TRY), (SHORT, f"{bad} 로 보낸다"), (SHORT, TRY, "--files", bad)):
                with self.subTest(bad=bad, given=given):
                    out = self.learn(*given, expected=1)
                    self.assertNotIn(bad, out)
                    self.assertNotIn(bad[-6:], out)
        self.assertEqual(list((self.kb / "log").iterdir()), [])

    def test_no_text_passes_for_a_key_or_a_person(self) -> None:
        for given in ((SHORT, f"{TRY} (by: person)"), (f"{SHORT} -> x", TRY), (SHORT, TRY, "--files", "a.py, by: person"), ("", TRY), (SHORT, " ")):
            with self.subTest(given=given):
                self.learn(*given, expected=1)
        self.assertEqual(list((self.kb / "log").iterdir()), [])

    def test_a_wrong_line_elsewhere_does_not_hide_the_lesson(self) -> None:
        self.write("## 교훈\n- [shop] 화살표가 없다\n")
        out = self.learn()
        self.assertIn("1 other line(s)", out)
        self.assertIn(TRY, self.lessons("--project", "shop"))

    def test_the_first_lesson_makes_the_log(self) -> None:
        code, said = self.call(log, "learn", SHORT, TRY, "--project", "shop", "--when", WHEN)
        self.assertEqual(code, 0, said)
        self.assertIn(TRY, self.call(log, "lessons", "--project", "shop")[1])


class TestNearlyTheSame(unittest.TestCase):
    def test_small_changes_are_the_same_and_another_meaning_is_not(self) -> None:
        same = (
            ("시험을 안 돌리고 끝났다고 했다 -> 끝내기 전에 시험을 돌린다", "시험을 안 돌리고 끝났다고 말했다 -> 끝내기 전에 시험을 꼭 돌린다"),
            ("The limit was wrong by one day -> try a week with a holiday first", "the limit was wrong by a day -> try a week with a holiday first."),
        )
        other = (
            ("환불 기한을 잘못 셌다 -> 5일로 센다", "환불 기한을 잘못 셌다 -> 7일로 센다"),
            ("기한이 틀렸다 -> 공휴일을 뺀다", "기한이 틀렸다 -> 공휴일을 빼지 않는다"),
            ("The limit was wrong -> count holidays", "The limit was wrong -> do not count holidays"),
            ("시험이 깨졌다 -> 창고 자료를 먼저 만든다", "화면이 비었다 -> 도서관 목록을 다시 읽는다"),
        )
        for expected, pairs in ((True, same), (False, other)):
            for one, two in pairs:
                with self.subTest(one=one, two=two):
                    self.assertIs(nearly_the_same(one, two), expected)


class TestTheHook(unittest.TestCase):
    def said(self, prompt: str, with_log: bool = True, agent: str = "claude", *, skills: tuple[str, ...] = ("map", "log")) -> str:
        with tempfile.TemporaryDirectory() as folder:
            hook = Path(folder) / "agent-src/hooks/skill_hint.py"
            hook.parent.mkdir(parents=True)
            hook.write_bytes(HOOK.read_bytes())
            (hook.parent.parent / "triggers.toml").write_bytes((HOOK.parent.parent / "triggers.toml").read_bytes())
            cli = ".agents" if agent in ("codex", "agy") else f".{agent}"
            for name in skills:
                skill = Path(folder) / cli / "skills" / name / "SKILL.md"
                skill.parent.mkdir(parents=True)
                skill.touch()
            if with_log:
                (Path(folder) / "work-log.toml").write_text('kb = "work"\n', encoding="utf-8")
            payload = {"lastUserInput": prompt, "invocationNum": 0} if agent == "agy" else {"prompt": prompt}
            done = subprocess.run(
                [sys.executable, "-I", str(hook), "--agent", agent], input=json.dumps(payload).encode(), capture_output=True,
                env={**os.environ, "GUNGYE_WIKI_CONFIG_DIR": folder})
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        if not done.stdout:
            return ""
        data = json.loads(done.stdout)
        return data["injectSteps"][0]["systemMessage"]["systemMessage"] if agent == "agy" else data["hookSpecificOutput"]["additionalContext"]

    def test_clone_correction_hint_requires_the_log_skill(self) -> None:
        prompt = "그게 아니라 지도 채워 줘"
        for agent in skill_hint.EVENTS:
            with self.subTest(agent=agent):
                self.assertEqual(self.said(prompt, agent=agent, skills=()), "")
                said = self.said(prompt, agent=agent, skills=("map",))
                self.assertIn("`map`", said)
                self.assertNotIn("`log`", said)

    def test_only_a_correction_gets_the_line_even_before_log_exists(self) -> None:
        for agent in skill_hint.EVENTS:
            self.assertIn("Learn at once", self.said("그게 아니라 7일이야", agent=agent))
        self.assertIn("Learn at once", self.said("그게 아니라 7일이야", with_log=False))
        self.assertEqual(self.said("이 함수가 뭐 하는지 설명해 줘"), "")

    def test_the_skill_is_still_named_beside_it(self) -> None:
        said = self.said("그게 아니라 지도 채워 줘")
        self.assertIn("`map`", said)
        self.assertIn("Learn at once", said)
        self.assertIn("`map`", self.said("그게 아니라 지도 채워 줘", with_log=False))

    def test_the_skill_has_the_part_that_the_line_names(self) -> None:
        self.assertIn("\n## Learn at once\n", (ROOT / "agent-src/skills/log/skill.src.md").read_text(encoding="utf-8"))

    def test_sentences(self) -> None:
        """`yes` and `no` as they are to be judged; `no?` sounds like a correction and is none, which costs one line."""
        rows = [line.split("\t") for line in SENTENCES.read_text(encoding="utf-8").splitlines() if line]
        self.assertGreaterEqual(min(sum(kind.startswith(k) for _, kind in rows) for k in ("yes", "no")), 40)
        for sentence, kind in rows:
            with self.subTest(sentence=sentence):
                self.assertEqual(skill_hint.looks_like_a_correction(sentence), kind != "no")

    def test_a_long_message_is_no_correction_and_no_text_keeps_the_hook_busy(self) -> None:
        self.assertFalse(skill_hint.looks_like_a_correction("그게 아니라 " + "가" * 2000))
        self.assertFalse(skill_hint.looks_like_a_correction("가 " * 200 + "그게 아니라"))
        for sign in ("아니", "왜 ", "a", "no ", "이거 ", " ", "you ", "\n", "또 같은 ", "("):
            skill_hint.looks_like_a_correction(sign * 60)

    def test_a_settings_folder_that_cannot_be_read_gives_nothing(self) -> None:
        with mock.patch.dict(os.environ, {"GUNGYE_WIKI_CONFIG_DIR": str(ROOT / "no-such-folder")}):
            self.assertFalse(skill_hint.has_a_work_log())


if __name__ == "__main__":
    unittest.main()
