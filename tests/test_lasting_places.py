"""A wiki rests on folders that stay: what a system or an AI tool clears away is not registered, and check says which sources do."""

from __future__ import annotations

import contextlib
import os
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

from gungye_wiki.adapters.lasting_places import not_lasting
from gungye_wiki.adapters.own_log import read_own_log
from gungye_wiki.adapters.system import passing_places
from gungye_wiki.adapters.system.passing_places import COPY, KEPT_BY_A_TOOL, TEMPORARY, is_temporary, passing_place
from gungye_wiki.domain.shell_words import quoted
from scripts import add_source, check, init
from scripts._wiring import load_kb_context
from tests.living_codec import read_rows
from tests.test_log_repos import RepoCase

_VARIABLES = ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "GEMINI_CLI_HOME", "CLAUDE_CODE_TMPDIR")


class LastingCase(RepoCase):
    """The tests lie among temporary files themselves, so one folder of theirs stands for those here."""

    def setUp(self) -> None:
        super().setUp()
        self.gone = self.tmp / "gone"
        self.stays = self.tmp / "stays"
        self.wiki = self.tmp / "wiki"
        for folder in (self.gone, self.stays):
            folder.mkdir()
            (folder / "a.md").write_text("# A\n", encoding="utf-8")
        environment = {name: value for name, value in os.environ.items() if name not in _VARIABLES}
        self.enterContext(mock.patch.dict("os.environ", environment, clear=True))

        def temporary() -> Iterator[Path]:
            yield self.gone

        self.real_temporary = passing_places.temporary_folders
        self.enterContext(mock.patch.object(passing_places, "temporary_folders", temporary))

    def made(self, *parts: str, within: Path | None = None) -> Path:
        folder = (within or self.home).joinpath(*parts)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "a.md").write_text("# A\n", encoding="utf-8")
        return folder

    def kind(self, folder: Path) -> tuple[str, str]:
        place = passing_place(folder)
        return (place.kind, place.tool) if place else ("", "")


class TestWhichFoldersGoAway(LastingCase):
    def test_temporary_folders_of_the_three_systems(self) -> None:
        named = list(self.real_temporary())
        for folder in (Path(tempfile.gettempdir()), Path("/tmp"), Path("/var/tmp")):
            self.assertIn(folder, named)
        with mock.patch.dict("os.environ", {"CLAUDE_CODE_TMPDIR": str(self.stays)}):
            self.assertIn(self.stays, list(self.real_temporary()))
        self.assertEqual(self.kind(self.gone), (TEMPORARY, ""))
        self.assertEqual(self.kind(self.gone / "not" / "there"), (TEMPORARY, ""))
        self.assertEqual(self.kind(self.stays), ("", ""))

    def test_a_path_through_a_link(self) -> None:
        link = self.stays / "linked"
        try:
            link.symlink_to(self.gone, target_is_directory=True)
        except OSError:
            self.skipTest("this account may not make links")
        self.assertEqual(self.kind(link), (TEMPORARY, ""))

    def test_another_case_where_the_system_takes_it_for_the_same_folder(self) -> None:
        other = self.tmp / "GONE"
        self.assertEqual(self.kind(other), (TEMPORARY, "") if other.exists() else ("", ""))

    def test_what_the_tools_keep(self) -> None:
        for tool, parts, kind in (
            ("Claude Code", (".claude", "projects", "p"), KEPT_BY_A_TOOL),
            ("Codex", (".codex", "sessions"), KEPT_BY_A_TOOL),
            ("Codex", (".codex", "worktrees", "a1", "shop"), COPY),
            ("Gemini CLI", (".gemini", "tmp", "h", "chats"), KEPT_BY_A_TOOL),
            ("Antigravity", (".gemini", "antigravity", "brain", "x"), KEPT_BY_A_TOOL),
            ("Claude Code", ("code", "shop", ".claude", "worktrees", "one"), COPY),
            ("Gemini CLI", ("code", "shop", ".gemini", "worktrees", "one"), COPY),
        ):
            with self.subTest(parts=parts):
                self.assertEqual(self.kind(self.made(*parts)), (kind, tool))
        self.assertEqual(self.kind(self.made(".claude", "skills")), ("", ""))  # written by a person, and stays
        self.assertEqual(self.kind(self.made("code", "shop", "worktrees", "one")), ("", ""))

    def test_a_tool_whose_folder_was_moved(self) -> None:
        with mock.patch.dict("os.environ", {"CLAUDE_CONFIG_DIR": str(self.stays / "claude"), "CODEX_HOME": str(self.stays / "codex")}):
            self.assertEqual(self.kind(self.made("claude", "projects", within=self.stays)), (KEPT_BY_A_TOOL, "Claude Code"))
            self.assertEqual(self.kind(self.made("codex", "worktrees", within=self.stays)), (COPY, "Codex"))

    def test_a_wiki_that_goes_away_with_it_is_free(self) -> None:
        sessions = self.made(".claude", "projects", "p")
        self.assertIsNotNone(not_lasting(self.gone, self.wiki))
        self.assertIsNotNone(not_lasting(sessions, self.gone / "wiki"))  # conversations are cleared on their own day
        self.assertIsNone(not_lasting(self.gone, self.gone / "wiki"))
        self.assertIsNone(not_lasting(self.made("code", "shop", ".claude", "worktrees", "one"), self.gone / "wiki"))
        self.assertIsNone(not_lasting(sessions, sessions / "wiki"))

    def test_temporary_files_are_told_apart(self) -> None:
        self.assertTrue(is_temporary(self.gone / "x"))
        self.assertFalse(is_temporary(self.stays))


class TestWhatIsRefused(LastingCase):
    def setUp(self) -> None:
        super().setUp()
        self.run_as(0, "--pack", "policy-docs", "--kb", str(self.wiki), "--name", "team", command=init)

    def source(self, folder: Path, *more: str, name: str = "docs", expected: int = 0) -> str:
        return self.run_as(expected, name, str(folder), "--kind", "doc", "--kb", str(self.wiki), *more, command=add_source)

    def test_a_new_source_and_a_move(self) -> None:
        said = self.source(self.gone, expected=1)
        self.assertIn("temporary files", said)
        self.assertIn("folder that stays", said)
        self.source(self.stays)
        self.assertIn("temporary files", self.source(self.gone, "--move", expected=1))
        self.assertIn("Claude Code", self.source(self.made(".claude", "projects", "p"), "--move", expected=1))

    def test_a_worktree_is_answered_with_the_main_clone(self) -> None:
        for at in (self.gone / "wt", self.shop / ".claude" / "worktrees" / "two"):
            self.git(self.shop, "worktree", "add", "-q", "-b", at.name, str(at))
            self.assertIn(f"main clone, {self.shop / 'src'}", self.source(at / "src", expected=1))

    def test_check_names_a_source_that_is_there_already(self) -> None:
        with mock.patch.object(passing_places, "temporary_folders", lambda: iter(())):
            self.source(self.gone)
        said = self.call("--offline", "--kb", str(self.wiki), command=check)[1]
        self.assertIn("WARN source 'docs'", said)
        self.assertIn(f"add_source.py docs {quoted('<folder>')} --kind doc --move", said)
        ctx = load_kb_context(str(self.wiki), sources="skip")
        self.assertEqual([Path(row["location"]) for row in read_rows(ctx.codec, str(ctx.dump_dir)).table("source")], [self.gone])  # nothing is deleted or moved

    def test_a_clone_with_work_in_it_is_judged_by_its_own_folder(self) -> None:
        self.run_as(0, "shop", str(self.shop), "--kind", "doc", "--kb", str(self.wiki), command=add_source)
        (self.shop / "src" / "refund.py").write_text("not committed", encoding="utf-8")  # so a copy of the commit is read
        with mock.patch.object(tempfile, "tempdir", str(self.gone)):  # where that copy is made
            said = self.call("--kb", str(self.wiki), command=check)[1]
        self.assertNotIn("is cleared away", said)

    def test_the_work_log_asks_the_same(self) -> None:
        folder = self.made(".claude", "projects", "q")
        (folder / "lessons.md").write_text("- x\n  because: y · 2026-12-27 · used 0\n", encoding="utf-8")
        self.assertIn("Claude Code", self.run_as(1, "files", "add", str(folder), "--project", "shop", typed="y\n"))
        inside = self.clone("kept", parent="home/.codex/sessions")
        self.assertIn("Codex", self.run_as(1, "repos", "add", str(inside), typed="y\n"))

    def test_a_clone_is_judged_by_the_log_whose_list_it_goes_into(self) -> None:
        practice = ("--kb", str(self.gone / "log"))  # none of the user's own, so what is set for the main log holds for it
        self.run_as(0, "--pack", "packs/work-log", *practice, "--name", "practice", "--visibility", "private", command=init)
        self.assertIn("temporary files", self.run_as(1, "repos", "add", str(self.clone("passing", parent="gone")), *practice, typed="y\n"))
        office = self.made("office")
        self.run_as(0, "apart", "add", str(office), "--kb", str(office / "log"), "--name", "office")
        copy = self.clone("one", parent="home/office/till/.claude/worktrees")
        with contextlib.chdir(office):  # a log kept apart is written only from below its folder
            self.assertIn("Claude Code", self.run_as(1, "repos", "add", str(copy), "--kb", str(office / "log"), typed="y\n"))
        own = read_own_log()
        self.assertEqual((own.repos, own.apart[0].repos), ((), ()))


if __name__ == "__main__":
    unittest.main()
