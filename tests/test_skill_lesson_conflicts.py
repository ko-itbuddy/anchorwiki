"""Skill and lesson comparisons, targeted rewrites and retirement checks."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401

from gungye_wiki.application.log_add_uc import confirm_line, to_confirm  # noqa: E402
from gungye_wiki.domain.lesson_doubles import Instruction, audit_lessons  # noqa: E402
from gungye_wiki.domain.lesson_files import Lesson, lesson_id  # noqa: E402
from gungye_wiki.domain.log_lessons import instruction_difference  # noqa: E402
from gungye_wiki.domain.skill_provenance import promoted_line, promotion_is_present, rewrite_instruction  # noqa: E402
from scripts import _log_lessons, log  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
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

    def test_rewrite_checks_opposite_polarity_and_changed_conditions(self) -> None:
        original = "Publish the final draft after review."
        lesson = Lesson("abcdef", "Never publish the final draft after review without sign-off.")
        self.assertEqual(instruction_difference(original, lesson.sentence), "contradiction")
        self.assertEqual(rewrite_instruction(original, lesson), promoted_line(lesson))
        monthly = Lesson("abc123", "Run the package checks every 30 days.")
        weekly = "Run the package checks every 7 days."
        with self.assertRaisesRegex(ValueError, "--line"):
            rewrite_instruction(weekly, monthly)
        self.assertEqual(rewrite_instruction(weekly, monthly, 1), promoted_line(monthly))
        with self.assertRaises(ValueError):
            rewrite_instruction(f"{weekly}\nRun the package checks every 365 days.", monthly, 1)


class PromotionCliTest(LogCase):
    def test_lesson_returns_when_the_skill_line_is_removed(self) -> None:
        self.write("## 교훈\n- [shared] Published too soon -> Never publish the draft. ^abc1\n")
        self.index()
        lesson = next(row["id"] for row in self.rows().table("node") if row["type"] == "lesson")
        project = self.tmp / "project"
        subprocess.run(["git", "init", "--quiet", str(project)], check=True)
        skill = project / "agent-src" / "skills" / "publication" / "skill.src.md"
        skill.parent.mkdir(parents=True)
        original = "# Publication\n\n- Publish the draft.\n"
        skill.write_text(original, encoding="utf-8")
        for directory in (project, skill.parent, *skill.parent.parents[:2]):
            directory.chmod(0o700)
        skill.chmod(0o600)
        subprocess.run(["git", "-C", str(project), "add", "--", str(skill)], check=True)
        kb = ("--kb", str(self.kb))
        query = ("lessons", "--all", "--all-projects", *kb)
        promote = ("lessons", "--all-projects", "--promote", lesson, "publication", *kb)
        self.enterContext(mock.patch.object(_log_lessons, "project_for_question", return_value="shared"))
        self.enterContext(mock.patch.object(Path, "cwd", return_value=project))
        self.assertIn("Never publish the draft.", self.run_ok(log, *query))
        preview = self.run_ok(log, *promote)
        self.assertIn("preview", preview)
        self.assertIn(f"+++ {skill}", preview)
        self.assertIn("-" + original.splitlines()[-1], preview)
        self.assertEqual(skill.read_text(encoding="utf-8"), original)
        applied = self.run_ok(log, *promote, "--apply", "--yes")
        self.assertIn(f"in a skill {lesson} -> {skill}", applied)
        self.assertIn("+" + skill.read_text(encoding="utf-8").splitlines()[-1], preview)
        self.assertNotIn("Never publish the draft.", self.run_ok(log, *query))
        skill.write_text(original, encoding="utf-8")
        self.assertIn("Never publish the draft.", self.run_ok(log, *query))

    @unittest.skipIf(os.name == "nt", "files on Windows have no group")
    def test_a_skill_that_the_group_may_write_is_named_with_the_command_that_lets_it_in(self) -> None:
        self.write("## 교훈\n- [shared] Published too soon -> Never publish the draft. ^abc1\n")
        self.index()
        lesson = next(row["id"] for row in self.rows().table("node") if row["type"] == "lesson")
        project = self.tmp / "project"
        before = os.umask(0o002)
        self.addCleanup(os.umask, before)
        subprocess.run(["git", "init", "--quiet", str(project)], check=True)
        skill = project / "agent-src" / "skills" / "publication" / "skill.src.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("# Publication\n\n- Publish the draft.\n", encoding="utf-8")
        kb = ("--kb", str(self.kb))
        promote = ("lessons", "--all-projects", "--promote", lesson, "publication", *kb)
        self.enterContext(mock.patch.object(_log_lessons, "project_for_question", return_value="shared"))
        self.enterContext(mock.patch.object(Path, "cwd", return_value=project))
        said = self.run_ok(log, "lessons", "--all-projects", "--audit-skills", *kb)
        line = next(line for line in said.splitlines() if "the skill publication is left out" in line)
        self.assertIn("group or others can write", line)
        command = shlex.split(line.partition("Repair: ")[2])
        self.assertEqual(command[:2], ["chmod", "go-w"])
        self.assertIn(str(skill), command)
        subprocess.run(command, check=True)
        self.assertIn("preview", self.run_ok(log, *promote))

    def _tracked_skill(self, owner: Path, name: str, original: str) -> Path:
        skill = owner / "skills" / name / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text(original, encoding="utf-8")
        for directory in (owner, skill.parent, skill.parent.parent):
            directory.chmod(0o700)
        skill.chmod(0o600)
        subprocess.run(["git", "init", "--quiet", str(owner)], check=True)
        subprocess.run(["git", "-C", str(owner), "add", "--", str(skill)], check=True)
        return skill

    def _register_publication_lesson(self, folder: Path, *kb: str) -> str:
        sentence = "Never publish the draft."
        lessons = folder / "lessons.md"
        lessons.write_text(f"- {sentence}\n  because: Draft was published too soon. · 2026-12-14 · used 0\n",
                           encoding="utf-8")
        with mock.patch.object(log, "_agrees", return_value=True):
            self.run_ok(log, "files", "add", str(lessons), "--project", "all", *kb)
        return lesson_id(sentence)

    def test_tracked_shared_skill_syncs_after_apply(self) -> None:
        owner = self.tmp / ".config" / "skillshare"
        original = "Publish the draft.\n"
        skill = self._tracked_skill(owner, "publication", original)
        kb = ("--kb", str(self.kb))
        lesson = self._register_publication_lesson(self.tmp, *kb)
        promote = ("lessons", "--all-projects", "--promote", lesson, "publication", *kb)
        run = subprocess.run
        synced: list[str] = []
        program = str(owner / "bin" / "skillshare")

        def observe(args: Any, *positional: Any, **kwargs: Any) -> Any:
            if args == [program, "sync"]:
                self.assertEqual(kwargs["cwd"], owner)
                synced.append(skill.read_text(encoding="utf-8"))
                return subprocess.CompletedProcess(args, 0)
            return run(args, *positional, **kwargs)

        with mock.patch("gungye_wiki.adapters.system.processes.on_path", return_value=program), mock.patch.object(subprocess, "run", side_effect=observe):
            preview = self.run_ok(log, *promote)
            self.assertIn(f"+++ {skill}", preview)
            self.assertEqual(skill.read_text(encoding="utf-8"), original)
            self.assertEqual(synced, [])
            self.assertIn(str(skill), self.run_ok(log, *promote, "--apply", "--yes"))
        self.assertEqual(synced, [skill.read_text(encoding="utf-8")])
        self.assertIn("+" + synced[0].strip(), preview)

    def test_apart_lesson_promotes_only_to_a_skill_inside_its_log_boundary(self) -> None:
        original = "Publish the draft.\n"
        shared = self._tracked_skill(self.tmp / ".config" / "skillshare", "publication", original)
        shared_before = shared.read_bytes()
        office = self.tmp / "office"
        owned = self._tracked_skill(office / "project", "owned-publication", original)
        apart = office / "log"
        self.run_ok(log, "apart", "add", str(office), "--kb", str(apart), "--name", "office")
        run = subprocess.run
        sync = mock.Mock(return_value=subprocess.CompletedProcess(["skillshare", "sync"], 0))

        def observe(args: Any, *positional: Any, **kwargs: Any) -> Any:
            if args == ["skillshare", "sync"]:
                return sync(args, *positional, **kwargs)
            return run(args, *positional, **kwargs)

        with mock.patch.object(Path, "cwd", return_value=office / "project"):
            lesson = self._register_publication_lesson(office)
            promote = ("lessons", "--all-projects", "--promote", lesson)
            with mock.patch.object(subprocess, "run", side_effect=observe):
                self.assertIn(f"+++ {owned}", self.run_ok(log, *promote, "owned-publication"))
                self.assertIn(str(owned), self.run_ok(log, *promote, "owned-publication", "--apply", "--yes"))
                self.assertIn(f"<!-- gungye-wiki-lesson:{lesson} -->", owned.read_text(encoding="utf-8"))
                for flags in ((), ("--apply", "--yes")):
                    with self.subTest(flags=flags):
                        code, out = self.call(log, *promote, "publication", *flags)
                        self.assertEqual(code, 1, out)
                        self.assertIn("the log office takes only files of lessons below", out)
                        self.assertNotIn("+++", out)
        self.assertEqual(shared.read_bytes(), shared_before)
        sync.assert_not_called()
        code, out = self.call(log, *promote, "publication", "--kb", str(apart))
        self.assertNotEqual(code, 0, out)
        self.assertIn("read and written only from there", out)

    def test_retry_explicit_sync_after_a_shared_skill_write(self) -> None:
        owner = self.tmp / ".config" / "skillshare"
        skill = self._tracked_skill(owner, "publication", "Publish the draft.\n")
        kb = ("--kb", str(self.kb))
        lesson = self._register_publication_lesson(self.tmp, *kb)
        apply = ("lessons", "--all-projects", "--promote", lesson, "publication", *kb, "--apply", "--yes")
        run = subprocess.run
        command = [str(owner / "bin" / "skillshare"), "sync"]
        sync = mock.Mock(side_effect=[subprocess.CompletedProcess(command, code) for code in (1, 0)])

        def observe(args: Any, *positional: Any, **kwargs: Any) -> Any:
            if args == command:
                return sync(args, *positional, **kwargs)
            return run(args, *positional, **kwargs)

        with mock.patch("gungye_wiki.adapters.system.processes.on_path", return_value=command[0]), mock.patch.object(subprocess, "run", side_effect=observe):
            code, out = self.call(log, *apply, "--sync")
            self.assertEqual(code, 1, out)
            self.assertIn("skillshare sync exited 1", out)
            written = skill.read_bytes()
            self.assertIn(f"<!-- gungye-wiki-lesson:{lesson} -->".encode(), written)
            self.assertIn("(+0)", self.run_ok(log, *apply, "--sync"))
            self.assertEqual(sync.call_count, 2)
            self.assertIn("(+0)", self.run_ok(log, *apply))
        self.assertEqual(sync.call_args_list, [mock.call(command, check=False, cwd=owner)] * 2)
        self.assertEqual(skill.read_bytes(), written)

    def test_audit_reads_project_root_rules(self) -> None:
        self.write("## 교훈\n- [shared] Too soon -> Never publish the draft. ^abc1\n")
        self.index()
        project = self.tmp / "project"
        subprocess.run(["git", "init", "--quiet", str(project)], check=True)
        (project / "AGENTS.md").write_text("Publish the draft.\n", encoding="utf-8")
        with mock.patch.object(Path, "cwd", return_value=project):
            out = self.run_ok(log, "lessons", "--all-projects", "--audit-skills", "--kb", str(self.kb))
        self.assertIn("AGENTS.md:1 <-> lesson:log.2026-12-14.abc1 contradiction", out)

    def test_instead_of_agent_lesson_waits_for_confirmation(self) -> None:
        self.write("## 교훈\n- [shop] Skipped -> Run the checks daily. (by: agent) ^abc1\n")
        self.index()
        kb = ("--kb", str(self.kb))
        replacement = "[shop] Schedule changed -> Run the checks weekly. (by: agent)"
        code, out = self.call(log, "add", "lesson", replacement, "--instead", "zzzz", *kb)
        self.assertEqual(code, 1, out)
        self.assertNotIn("weekly", str(self.nodes()))
        saved = self.run_ok(log, "add", "lesson", replacement, "--instead", "abc1", *kb)
        self.assertIn("고치자는 제안", saved)
        out = self.run_ok(log, "lessons", "--all", "--all-projects", *kb)
        self.assertIn("Run the checks weekly.", out)
        self.assertIn("Run the checks daily.", out)
        self.assertIn("고치자는 제안", out)

    def test_proposal_overrules_human_lesson_when_promoted_without_reindex(self) -> None:
        self.write("## 교훈\n- [shop] Skipped -> Run the checks daily. (by: person) ^abc1\n")
        self.index()
        kb = ("--kb", str(self.kb))
        query = ("lessons", "--all", "--all-projects", *kb)
        replacement = "[shop] Schedule changed -> Run the checks weekly. (by: agent)"
        out = self.run_ok(log, "add", "lesson", replacement, "--instead", "abc1", *kb)
        self.assertIn("^abc1 remains active until confirmed", out)
        self.assertIn("고치자는 제안", out)
        self.assertIn("Run the checks daily.", self.run_ok(log, *query))
        proposal, = self.nodes().keys() - {"abc1"}
        ctx = load_kb_context(str(self.kb), sources="skip")
        dump = str(ctx.dump_dir)
        asked, = to_confirm(ctx.fs, ctx.codec, ctx.pack, kb_dir=str(self.kb), dump_dir=dump, ids=[proposal])
        self.assertEqual(confirm_line(ctx.codec, ctx.clock, dump, ctx.pack, ctx.check_rows, asked), "")
        out = self.run_ok(log, *query)
        self.assertIn("Run the checks weekly.", out)
        self.assertNotIn("Run the checks daily.", out)
