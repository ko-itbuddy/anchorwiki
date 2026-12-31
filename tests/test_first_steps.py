"""The first steps of a new wiki: what needs a yes is said once and with one command, and an empty wiki says what comes next."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters import program
from gungye_wiki.adapters.vcs import all_settings, waiting
from gungye_wiki.domain.shell_words import quoted

ROOT = Path(__file__).resolve().parents[1]


class FirstStepsTest(unittest.TestCase):
    def setUp(self) -> None:
        top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.project, self.kb = top / "project", top / "project" / "kb"
        self.project.mkdir()
        (top / "home").mkdir(mode=0o700)
        self.env = dict(os.environ, HOME=str(top / "home"), USERPROFILE=str(top / "home"), GUNGYE_WIKI_CONFIG_DIR=str(top / "cfg"),
                        GUNGYE_WIKI_CACHE_DIR=str(top / "cache"), GIT_CONFIG_NOSYSTEM="1")
        subprocess.run(["git", "init", "-q", str(self.project)], env=self.env, check=True)

    def run_(self, script: str, *words: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(ROOT / "scripts" / f"{script}.py"), *words, "--kb", str(self.kb)], env=self.env,
                              capture_output=True, encoding="utf-8", errors="replace")

    def test_an_empty_wiki_says_so_once_and_what_comes_next(self) -> None:
        self.assertEqual(self.run_("init", "--pack", "code-repo").returncode, 0)
        done = self.run_("check")
        self.assertEqual(done.returncode, 1, done.stdout)
        failed = [line for line in done.stdout.splitlines() if line.startswith("FAIL")]
        self.assertEqual(len(failed), 1, done.stdout)
        self.assertIn("nothing in this wiki yet", failed[0])
        self.assertIn("add_source", failed[0])

    def test_a_fresh_copy_whose_database_is_not_built_yet_is_no_failure(self) -> None:
        (self.project / "notes").mkdir()
        (self.project / "notes" / "a.md").write_text("# greenhouse\n\nIt opens at nine.\n", encoding="utf-8")
        for words in (("add", "notes"), ("-c", "user.name=t", "-c", "user.email=t@example.org", "commit", "-qm", "notes")):  # committed content is what is read
            subprocess.run(["git", "-C", str(self.project), *words], env=self.env, check=True)
        self.assertEqual(self.run_("init", "--pack", "code-repo").returncode, 0)
        self.assertEqual(self.run_("add_source", "notes", str(self.project / "notes"), "--kind", "doc").returncode, 0)
        self.assertEqual(self.run_("update").returncode, 0)
        (self.kb / "kb.db").unlink()  # what a clone has: the files of the wiki, and no database of this computer
        done = self.run_("check")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        waits = [line for line in done.stdout.splitlines() if "C4_store_fresh" in line]
        self.assertEqual(len(waits), 1, done.stdout)
        self.assertTrue(waits[0].startswith("NOT YET"), waits[0])
        self.assertIn(f"--kb {quoted(str(self.kb))}", waits[0])

    def test_git_settings_that_wait_are_said_by_init_and_no_command_shows_where_in_the_program_it_stopped(self) -> None:
        subprocess.run(["git", "config", "core.editor", "mine"], cwd=self.project, env=self.env, check=True)
        done = self.run_("init", "--pack", "code-repo")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((done.stdout + done.stderr).count(" trust --kb "), 1, done.stdout + done.stderr)
        for script, words in (("check", ()), ("pack", ("add", "concept")), ("query", ("words",))):
            with self.subTest(script):
                done = self.run_(script, *words)
                self.assertEqual(done.returncode, 4, done.stderr)
                self.assertIn(" trust --kb ", done.stderr)
                self.assertNotIn("Traceback", done.stderr)
                self.assertNotIn("trusted-folders.txt", done.stderr)


    @unittest.skipIf(os.name == "nt", "the line is run with sh")
    def test_the_printed_line_runs_from_any_folder_with_the_settings_of_the_program(self) -> None:
        subprocess.run(["git", "config", "core.editor", "mine"], cwd=self.project, env=self.env, check=True)
        said = self.run_("init", "--pack", "code-repo").stdout
        line = next(line.strip() for line in said.splitlines() if " trust --kb " in line)
        self.assertTrue(line.startswith(f"GUNGYE_WIKI_CONFIG_DIR={quoted(self.env['GUNGYE_WIKI_CONFIG_DIR'], False)} sh "), line)
        pasted = subprocess.run(["sh", "-c", line], cwd=self.project.parent, env=dict(self.env, GUNGYE_WIKI_CONFIG_DIR=""), input="y\n",
                                capture_output=True, encoding="utf-8", errors="replace")
        self.assertEqual(pasted.returncode, 4, pasted.stdout + pasted.stderr)  # found the program and the wiki; no terminal, no yes
        self.assertIn("core.editor", pasted.stderr)


class TerminalLineTest(unittest.TestCase):
    def test_anc_only_for_this_program_with_the_ordinary_settings(self) -> None:
        settings = str(Path(tempfile.gettempdir()).resolve() / "its own")
        with mock.patch.dict(os.environ):
            os.environ.pop("GUNGYE_WIKI_CONFIG_DIR", None)
            for installed, said in ((True, "gye trust"), (False, f"{program.starter(ROOT, False)} trust")):
                with mock.patch.object(program, "_installed_starts", return_value=installed):
                    self.assertEqual(program.terminal_line("trust", ROOT, windows=False), said)
            os.environ["GUNGYE_WIKI_CONFIG_DIR"] = settings
            with mock.patch.object(program, "_installed_starts", return_value=True):
                self.assertEqual(program.terminal_line("trust", ROOT, windows=False),
                                 f"GUNGYE_WIKI_CONFIG_DIR={quoted(settings, False)} {program.starter(ROOT, False)} trust")
                self.assertEqual(program.terminal_line("trust", ROOT, windows=True),
                                 f"$env:GUNGYE_WIKI_CONFIG_DIR = {quoted(settings, True)}; {program.starter(ROOT, True)} trust")


class WaitingListTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(self.top / "cfg")))

    def test_each_folder_once_and_nothing_that_is_no_plain_full_path(self) -> None:
        for folder in (self.top / "one", self.top / "one", Path("relative"), self.top / "two\nthree", self.top / ("x" * 2000)):
            waiting.note_waiting(folder)
        self.assertEqual(waiting.waiting(), [self.top / "one"])
        with waiting.waiting_file().open("a", encoding="utf-8") as out:
            out.write("\x1b[2Jred\n../up\n\n")
        self.assertEqual(waiting.waiting(), [self.top / "one"])
        waiting.no_longer_waiting([self.top / "one"])
        self.assertEqual(waiting.waiting(), [])

    def test_the_list_has_an_end(self) -> None:
        for number in range(150):
            waiting.note_waiting(self.top / str(number))
        self.assertEqual(len(waiting.waiting()), 100)


class AnnexSettingsTest(unittest.TestCase):
    def test_only_what_git_annex_writes_is_named_as_its_own(self) -> None:
        settings = [("annex.uuid", "1"), ("filter.annex.clean", "git-annex smudge --clean -- %f"), ("filter.annex.smudge", "evil")]
        said = all_settings.everything(settings, [])[0].splitlines()[-1]
        self.assertTrue(said.endswith("like the rest: annex.uuid, filter.annex.clean"), said)


if __name__ == "__main__":
    unittest.main()
