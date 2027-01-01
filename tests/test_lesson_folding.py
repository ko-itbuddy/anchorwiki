"""A lesson that a loaded skill or rule really holds is not injected whole, and two hooks do not inject one lesson twice."""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401
from tests import test_lesson_hooks as base

from gungye_wiki.adapters import lesson_hook_store
from gungye_wiki.domain.lesson_files import Lesson, new_lesson

FIRST = "Keep the refund ledger append-only."
SECOND = "Write the refund reason beside each entry."
LOOSE = "Round refunds only at the last step."
MODES = ((), ("--plugin",))


class TestLessonFolding(unittest.TestCase):
    setUp_of_hooks = base.TestLessonHooks.setUp
    _run = base.TestLessonHooks._run

    def setUp(self) -> None:
        self.setUp_of_hooks()
        own_folders = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": "", "CODEX_HOME": ""})  # the tools of whoever runs this
        own_folders.start()
        self.addCleanup(own_folders.stop)
        self.first, self.second, self.loose = (self._lesson(sentence) for sentence in (FIRST, SECOND, LOOSE))
        self.source.write_text("".join(one.raw + "\n" for one in (self.first, self.second, self.loose)), encoding="utf-8")

    def _lesson(self, sentence: str) -> Lesson:
        return new_lesson(sentence, "The source of each transaction must be visible.", "2026-01-31",
                          files=(base.FILE,), held_by="refunds")

    def _file(self, relative: str, *held: Lesson, head: str = "") -> Path:
        file = self.home / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        marks = "".join(f"<!-- lesson:{one.id} -->" for one in held)
        file.write_text(f"{head}# refunds\n\n{marks}What to do with refunds.\n", encoding="utf-8")
        return file

    def _skill(self, *held: Lesson) -> Path:
        return self._file(".claude/skills/refunds/SKILL.md", *held)

    def _context(self, data: dict[str, object], *mode: str, agent: str = "claude") -> str:
        raw = self._run("guard.py", agent, data, *mode).strip()
        return json.loads(raw).get("hookSpecificOutput", {}).get("additionalContext", "") if raw else ""

    def _write(self, session: str, **more: object) -> dict[str, object]:
        return {"session_id": session, "tool_name": "Write", "tool_input": {"file_path": base.FILE}, **more}

    def _open_skill(self, session: str, *mode: str, **more: object) -> None:
        self._context({"session_id": session, "tool_name": "Skill", "tool_input": {"skill": "refunds"}, **more}, *mode)

    def test_held_lessons_become_one_line_and_the_rest_stays_whole(self) -> None:
        skill = self._skill(self.first, self.second)
        for mode in MODES:
            with self.subTest(mode=mode):
                context = self._context(self._write(f"held-{len(mode)}"), *mode)
                self.assertNotIn(FIRST, context)
                self.assertNotIn(SECOND, context)
                self.assertIn(self.loose.raw, context)
                self.assertNotIn("also in the skill", context)
                lines = [line for line in context.splitlines() if str(skill) in line]
                self.assertEqual(len(lines), 1, context)
                self.assertIn("2 lessons", lines[0])
                self.assertIn("`refunds`", lines[0])
                self.assertEqual(self._context(self._write(f"held-{len(mode)}"), *mode), "")

    def test_nothing_of_a_skill_opened_here_until_the_context_is_reset(self) -> None:
        self._skill(self.first, self.second, self.loose)
        for mode in MODES:
            with self.subTest(mode=mode):
                session = f"open-{len(mode)}"
                self._open_skill(session, *mode)
                self.assertEqual(self._context(self._write(session), *mode), "")
                self._run("session_start.py", "claude", {"session_id": session, "source": "compact"})
                self.assertIn("3 lessons", self._context(self._write(session), *mode))

    def test_a_skill_opened_by_a_subagent_or_not_for_it_counts_as_unread(self) -> None:
        self._skill(self.first, self.second, self.loose)
        self._open_skill("by-helper", agent_id="helper-1")
        self.assertIn("3 lessons", self._context(self._write("by-helper")))
        self._open_skill("for-helper")
        self.assertIn("3 lessons", self._context(self._write("for-helper", agent_id="helper-1")))

    def test_a_page_of_a_skill_is_not_read_by_opening_the_skill(self) -> None:
        self._skill()
        page = self._file(".claude/skills/refunds/references/ledger.md", self.first, self.second, self.loose)
        self._open_skill("page")
        context = self._context(self._write("page"))
        self.assertIn("3 lessons", context)
        self.assertIn(str(page), context)

    def test_a_rule_says_nothing_only_to_the_tool_that_always_loads_it(self) -> None:
        rule = self._file(".claude/rules/refunds.md", self.first, self.second, self.loose)
        self.assertEqual(self._context(self._write("claude-rule")), "")
        self.assertIn(str(rule), self._context(self._write("codex-rule"), agent="codex"))
        self.assertIn(str(rule), self._context(self._write("helper-rule", agent_id="helper-1")))
        self._file(".claude/rules/refunds.md", self.first, self.second, self.loose, head="---\npaths:\n  - \"src/**\"\n---\n")
        self.assertIn(str(rule), self._context(self._write("path-rule")))

    def test_a_skill_without_the_mark_folds_nothing(self) -> None:
        self._skill()
        context = self._context(self._write("unmarked"))
        for lesson in (self.first, self.second, self.loose):
            self.assertIn(lesson.raw, context)

    def test_two_hooks_that_both_read_before_either_wrote_say_a_lesson_once(self) -> None:
        given = ("Write", {"file_path": base.FILE}, str(self.project), "both")
        with mock.patch.object(lesson_hook_store.LocalLessonHookStore, "shown", return_value=set()):
            first, second = base.lessons.lessons_for_tool(*given), base.lessons.lessons_for_tool(*given)
        self.assertIn(FIRST, first)
        self.assertEqual(second, "")


if __name__ == "__main__":
    unittest.main()
