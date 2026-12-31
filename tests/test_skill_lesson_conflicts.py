"""Skill and lesson comparisons, targeted rewrites and retirement checks."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401

from kagkit.adapters.ai_skills import SkillSource  # noqa: E402
from kagkit.domain.lesson_doubles import Instruction, audit_lessons  # noqa: E402
from kagkit.domain.lesson_files import Lesson  # noqa: E402
from kagkit.domain.skill_provenance import promoted_line, promotion_is_present, rewrite_instruction  # noqa: E402
from scripts import _log_lessons, log  # noqa: E402
from tests.test_log_index import LogCase  # noqa: E402


class SkillLessonTest(unittest.TestCase):
    def test_audit_reports_lines_and_scope(self) -> None:
        lessons = [
            Lesson("a", "Never run database migrations on the worker.", project="work"),
            Lesson("b", "Check packs/work-log/catalog first."),
            Lesson("c", "Check packs/work-log/catalog first!"),
        ]
        result = audit_lessons(lessons, [Instruction("deploy", 4, "Run database migrations on the worker.")], min_count=2)
        self.assertIn(("deploy:4", "a", "contradiction"), result.conflicts)
        self.assertIn(("b", "c"), result.duplicates)
        self.assertEqual(result.scope, ("b", "c"))
        self.assertEqual(result.candidates[0].count, 2)

    def test_rewrite_replaces_conflict_and_retirement_checks_exact_sentence(self) -> None:
        lesson = Lesson("abcdef", "Never publish the draft.")
        text = "# Publish\n\n- Publish the draft.\n- Keep the review.\n"
        changed = rewrite_instruction(text, lesson, 3)
        self.assertEqual(changed, f"# Publish\n\n- {promoted_line(lesson)}\n- Keep the review.\n")
        self.assertTrue(promotion_is_present(changed, lesson))
        self.assertFalse(promotion_is_present(changed.replace(lesson.sentence, "Publish the draft."), lesson))


class PromotionCliTest(LogCase):
    def test_lesson_returns_when_the_skill_line_is_removed(self) -> None:
        self.write("## 교훈\n- [shared] Published too soon -> Never publish the draft. ^abc1\n")
        self.index()
        lesson = next(row["id"] for row in self.rows().table("node") if row["type"] == "lesson")
        subprocess.run(["git", "init", "--quiet", str(self.tmp)], check=True)
        (self.tmp / ".gitignore").write_text("/skills/\n", encoding="utf-8")
        skill = self.tmp / "skills" / "publication" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        original = "# Publication\n\n- Publish the draft.\n"
        skill.write_text(original, encoding="utf-8")
        kb = ("--kb", str(self.kb))
        query = ("lessons", "--all", "--all-projects", *kb)
        promote = ("lessons", "--all-projects", "--promote", lesson, "publication", *kb)
        self.enterContext(mock.patch.object(_log_lessons, "project_for_question", return_value="shared"))
        self.enterContext(mock.patch.object(_log_lessons, "skill_sources",
                                            return_value=(SkillSource("publication", skill, self.tmp, False),)))
        self.assertIn("Never publish the draft.", self.run_ok(log, *query))
        self.assertIn("preview", self.run_ok(log, *promote))
        self.assertEqual(skill.read_text(encoding="utf-8"), original)
        self.assertIn("in a skill", self.run_ok(log, *promote, "--apply", "--yes"))
        self.assertNotIn("Never publish the draft.", self.run_ok(log, *query))
        skill.write_text(original, encoding="utf-8")
        self.assertIn("Never publish the draft.", self.run_ok(log, *query))
