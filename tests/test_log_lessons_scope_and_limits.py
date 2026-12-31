"""Fast checks for lesson page bounds, automatic clone scope, and shown history."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest import mock

import tests  # noqa: F401

from gungye_wiki.adapters.lessons_shown import reset_shown
from gungye_wiki.adapters.own_log import OwnLog, OwnRepo
from gungye_wiki.domain.lesson_files import Lesson
from gungye_wiki.domain.lesson_page import MOST_LETTERS, MOST_SHOWN, overflow_index
from scripts import _log_lessons
from scripts._wiring import KBContext


class LessonPageBounds(unittest.TestCase):
    def test_page_limits_are_expanded(self) -> None:
        self.assertEqual((MOST_SHOWN, MOST_LETTERS), (50, 24_000))

    def test_overflow_index_names_every_hidden_fitting_lesson_on_one_line(self) -> None:
        lessons = [Lesson("l1", "alpha beta", day="2026-12-01"), Lesson("l2", "gamma delta extra", day="2026-12-02")]
        line = overflow_index(lessons, 1)
        self.assertEqual(line, "More lessons: l2: gamma delta extra")
        self.assertNotIn("\n", line)


class LessonScope(unittest.TestCase):
    def test_registered_files_in_current_clone_auto_scope_and_support_comparison(self) -> None:
        ctx = cast(KBContext, SimpleNamespace(kb_dir="/kb", fs=object()))
        own = OwnLog()
        with mock.patch.object(_log_lessons, "_clone_around", return_value="/repo"), mock.patch.object(
            _log_lessons, "settings_of", return_value=own
        ), mock.patch.object(
            _log_lessons, "sources_of_lessons", return_value=[{"settings_json": '{"project":"shop"}'}]
        ), mock.patch.object(
            _log_lessons, "resolve_source", return_value=SimpleNamespace(location="/repo/lessons.md")
        ), mock.patch.object(_log_lessons.os.path, "samefile", return_value=True):
            self.assertEqual(_log_lessons._file_projects(ctx, "/repo"), {"shop"})
            self.assertEqual(_log_lessons.project_for_question(ctx, "", False), "shop")
            asked = _log_lessons.Asked(project="shop")
            found = _log_lessons._for_files(ctx, asked, {"shop"})
        self.assertEqual(found.repo("shop"), OwnRepo("shop", "/repo"))

    def test_all_projects_opt_out_keeps_scope_empty(self) -> None:
        with mock.patch.object(_log_lessons, "_auto_project", return_value="shop"):
            ctx = cast(KBContext, SimpleNamespace(kb_dir="/kb", fs=object()))
            self.assertEqual(_log_lessons.project_for_question(ctx, "", True), "")
            self.assertEqual(_log_lessons.project_for_question(ctx, "manual", True), "manual")

    def test_existing_registered_repo_also_sets_project_scope(self) -> None:
        ctx = cast(KBContext, SimpleNamespace(kb_dir="/kb", fs=object()))
        with mock.patch.object(_log_lessons, "_clone_around", return_value="/repo"), mock.patch.object(
            _log_lessons, "settings_of", return_value=OwnLog(repos=(OwnRepo("shop", "/repo"),))
        ), mock.patch.object(_log_lessons, "_is_the_clone", return_value=True), mock.patch.object(
            _log_lessons, "_file_projects", return_value=set()
        ):
            self.assertEqual(_log_lessons.project_for_question(ctx, "", False), "shop")


class ShownReset(unittest.TestCase):
    def test_reset_removes_only_the_shown_tsv(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            shown = Path(folder) / "shown.tsv"
            kept = Path(folder) / "other.tsv"
            shown.write_text("session data\n", encoding="utf-8")
            kept.write_text("keep\n", encoding="utf-8")
            with mock.patch("gungye_wiki.adapters.lessons_shown.shown_file", return_value=shown):
                reset_shown()
            self.assertFalse(shown.exists())
            self.assertEqual(kept.read_text(encoding="utf-8"), "keep\n")
