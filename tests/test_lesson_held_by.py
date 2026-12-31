"""A lesson that is marked as held in a skill or rule: `check` names it when no AI tool on this computer was found to load that skill."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.ai_skills import loaded_by_ai_tools  # noqa: E402
from gungye_wiki.domain.lesson_files import held_by_none_of, read_lessons  # noqa: E402
from scripts import check  # noqa: E402
from tests.test_log_files import FIRST, SECOND, FilesCase  # noqa: E402


def held(text: str, mark: str) -> str:
    return text.replace(" · 2026-12-1", f". held by: {mark} · 2026-12-1")


def put(file: Path) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("x\n", encoding="utf-8")


class TestWhatIsLoaded(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve()
        self.home = self.top / "home"
        self.home.mkdir()
        without = mock.patch.dict(os.environ)
        without.start()
        self.addCleanup(without.stop)
        for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME"):
            os.environ.pop(name, None)

    def test_the_folders_of_every_tool_count(self) -> None:
        for number, place in enumerate((
            ".claude/skills/{}/SKILL.md", ".claude/rules/team/{}.md", ".claude/agents/{}.md", ".claude/plugins/cache/shop/tools/1.0/skills/{}/SKILL.md",
            ".agents/skills/{}/SKILL.md", ".agents/rules/{}.md", ".codex/skills/{}/SKILL.md", ".codex/skills/.system/{}/SKILL.md",
            ".gemini/skills/{}/SKILL.md", ".gemini/antigravity/skills/{}/SKILL.md", ".gemini/extensions/shop/skills/{}/SKILL.md",
        )):
            with self.subTest(place):
                put(self.home / place.format(f"one{number}"))
                found = loaded_by_ai_tools([], self.home)
                self.assertIn(f"one{number}", found.names)
                self.assertIn(self.home / place.partition("/")[0], found.places)

    def test_a_folder_that_a_variable_names_counts(self) -> None:
        put(self.top / "elsewhere" / "skills" / "one" / "SKILL.md")
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.top / "elsewhere")
        self.assertEqual(loaded_by_ai_tools([], self.home).names, {"one"})

    def test_a_folder_without_its_skill_and_a_store_of_skills_load_nothing(self) -> None:
        (self.home / ".claude" / "skills" / "empty").mkdir(parents=True)
        put(self.home / "store" / "skills" / "kept" / "SKILL.md")
        found = loaded_by_ai_tools([], self.home)
        self.assertEqual((found.names, found.places), (frozenset(), ()))

    def test_a_project_counts_only_where_it_is_given(self) -> None:
        shop = self.home / "code" / "shop"
        (shop / ".git").mkdir(parents=True)
        put(shop / ".claude" / "skills" / "of-shop" / "SKILL.md")
        put(self.home / "code" / "library" / ".claude" / "skills" / "of-library" / "SKILL.md")
        file = shop / ".agents" / "lessons.md"
        put(file)
        for place in (file, shop):
            with self.subTest(place):
                found = loaded_by_ai_tools([place], self.home)
                self.assertEqual((found.names, found.places, found.projects), ({"of-shop"}, (), (shop,)))
        self.assertEqual(loaded_by_ai_tools([self.home / "code" / "away"], self.home).projects, ())


class TestTheMark(unittest.TestCase):
    def test_a_mark_is_written_by_hand(self) -> None:
        for mark in ("team-start", "Team-Start", "skill team-start", "스킬 `team-start`", "shop:team-start", "rules/team-start.md", "refunds, team-start"):
            with self.subTest(mark):
                lessons = read_lessons(held(SECOND, mark).encode("utf-8")).lessons
                self.assertEqual(lessons[0].held_by, mark)
                self.assertFalse(held_by_none_of({"team-start"}, lessons))
                self.assertEqual(held_by_none_of({"team"}, lessons), {mark: 1})

    def test_only_lessons_in_force_count(self) -> None:
        old = held(FIRST, "refunds").replace("because: ", "because: [overruled by abcdef] ")
        self.assertFalse(held_by_none_of({"x"}, read_lessons((old + SECOND).encode("utf-8")).lessons))


class TestTheCheck(FilesCase):
    def setUp(self) -> None:
        super().setUp()
        self.home = self.tmp / "home-of-tools"
        put(self.home / ".claude" / "skills" / "team-start" / "SKILL.md")
        patched = mock.patch.object(Path, "home", return_value=self.home)
        patched.start()
        self.addCleanup(patched.stop)

    def checked(self) -> str:
        return self.run_as(0, "--kb", str(self.kb), command=check)

    def test_it_is_named_until_a_tool_loads_the_skill(self) -> None:
        self.put(held(FIRST, "refund-days") + held(SECOND, "team-start"))
        self.name(self.file)
        said = self.checked()
        self.assertIn("NOTE 1 lesson is marked as held in a skill or rule that no AI tool was found to load: `refund-days` (1).", said)
        self.assertIn("Looked at the names in ~/.claude and in 1 project (", said)
        self.assertIn("log.py repos add", said)
        put(self.shop / ".claude" / "skills" / "refund-days" / "SKILL.md")
        self.assertNotIn("marked as held", self.checked())

    def test_nothing_is_said_where_no_tool_is_or_no_lesson_has_a_mark(self) -> None:
        self.put(held(FIRST, "refund-days"))
        self.name(self.file)
        with mock.patch.object(Path, "home", return_value=self.tmp / "nobody"):
            self.assertNotIn("marked as held", self.checked())
        self.put(FIRST)
        self.run_as(0, "index")  # the line says something else now: the file is read again before the check
        self.assertNotIn("marked as held", self.checked())


if __name__ == "__main__":
    unittest.main()
