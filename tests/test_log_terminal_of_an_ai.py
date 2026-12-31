"""An AI tool can open a terminal of its own and type "y" into it: where the work log wants a person, that counts as nobody."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from unittest import mock

from gungye_wiki.adapters.ai_session import NAMES
from gungye_wiki.adapters.own_log import own_log_file, read_own_log
from scripts import init
from tests.test_log_repos import RepoCase
from tests.test_log_write import DAY
from tests.test_peers import ROOT


class TestTheTerminalOfAnAI(RepoCase):
    def test_no_question_takes_its_answer(self) -> None:
        self.add("lesson", "[shop] 짧았다 -> 더한다 ^l1")
        self.run_as(0, "index")
        team = self.tmp / "team"
        self.run_as(0, "--pack", "packs/work-log", "--kb", str(team), "--name", "team", "--visibility", "private", command=init)  # not on the list
        (self.shop / "lessons.md").write_text("- Try a week first\n  because: x · 2026-12-14 · used 0\n", encoding="utf-8")
        before, listed = self.day.read_bytes(), own_log_file().read_bytes()
        for mark in NAMES:
            for args, typed in (
                (("repos", "add", str(self.shop)), "y\n"), (("share", "l1", "--to", str(team)), "y\n"), (("confirm", "l1"), "l1\n"),
                (("init", "--kb", str(self.tmp / "second"), "--name", "second"), "y\n"), (("add", "done", "[shop] x (by: person)", "--day", DAY), "y\n"),
                (("files", "add", str(self.shop / "lessons.md"), "--project", "shop"), "y\n"),
            ):
                with self.subTest(mark, verb=args[0]), mock.patch.dict(os.environ, {mark: "1"}):
                    out = self.run_as(4, *args, typed=typed)
                    self.assertNotIn("[y/N]", out)  # nothing is asked at all
                    self.assertIn(mark, out)  # a person whose window has the mark from such a tool is told so
        self.assertEqual((self.day.read_bytes(), own_log_file().read_bytes()), (before, listed))
        self.assertFalse((self.tmp / "second").exists() or list(team.glob("log/*.md")))
        self.assertEqual([row["name"] for row in self.rows().table("source") if row["kind"] == "lessons"], [])

    def test_a_line_without_a_writer_is_that_of_the_ai(self) -> None:
        with mock.patch.dict(os.environ, {NAMES[0]: "1"}):
            self.add("done", "[shop] 고침 ^a1", typed="y\n")
        self.assertIn("by: agent", self.day.read_text(encoding="utf-8"))

    def test_uninitialized_read_does_not_print_ai_terminal_warning(self) -> None:
        own_log_file().unlink(missing_ok=True)
        with mock.patch.dict(os.environ, {"ANTIGRAVITY_CONVERSATION_ID": "1"}):
            out = self.run_as(4, "lessons", "--files", "x.py", typed="n\n")
        self.assertNotIn("this terminal was started by an AI tool", out)
        self.assertIn("there is no work log yet", out)

    @unittest.skipUnless(sys.platform != "win32", "needs a terminal of its own")
    def test_in_a_real_pseudo_terminal(self) -> None:
        import pty

        for marks, code, repos in (({NAMES[0]: "1"}, 4, 0), ({}, 0, 1)):
            ours, theirs = pty.openpty()
            os.write(ours, b"y\n")
            done = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "log.py"), "repos", "add", str(self.shop)],
                stdin=theirs, capture_output=True, text=True, encoding="utf-8", check=False, env={**os.environ, **marks})
            os.close(ours)
            os.close(theirs)
            self.assertEqual((done.returncode, len(read_own_log().repos)), (code, repos), done.stdout + done.stderr)


del RepoCase

if __name__ == "__main__":
    unittest.main()
