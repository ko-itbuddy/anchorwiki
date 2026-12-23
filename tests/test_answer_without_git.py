"""Plain folders without git: the answer still compares them, and says so. What needs git is refused in one line."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from kagkit.adapters.vcs.git_env import git_env
from kagkit.adapters.vcs.git_vcs import GitVersionControl
from kagkit.domain.model import Source, SourceUnreachableError
from scripts import add_source, answer, build, ingest, init, query
from tests.test_peers import run

OLD, NEW = "A refund takes three days.", "A refund takes nine days."


class TestAnswerWithoutGit(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.kb, self.notes = str(self.tmp / "kb"), self.tmp / "notes"
        self.notes.mkdir()
        self.write(OLD)
        self.ok(init, "--kb", self.kb, "--pack", "packs/policy-docs", "--name", "try", "--visibility", "private")
        self.ok(add_source, "notes", "../notes", "--kind", "doc", "--kb", self.kb)
        self.ok(ingest, "--kb", self.kb)
        self.ok(build, "--kb", self.kb)

    def write(self, text: str) -> None:
        (self.notes / "b.md").write_text(f"# Refund\n\n{text}\n", encoding="utf-8")

    def ok(self, script: object, *args: str) -> str:
        code, said = run(script, *args)
        self.assertEqual(code, 0, said)
        return said

    def without_git(self) -> None:
        (self.tmp / "empty").mkdir()
        patch = mock.patch.dict(os.environ, {"PATH": str(self.tmp / "empty")})
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_first_answer_says_that_it_has_just_read_the_original(self) -> None:
        said = self.ok(answer, "refund", "--kb", self.kb)
        self.assertIn("notes from this machine, last checked just now", said)
        self.assertNotIn("never", said)

    def test_a_change_is_seen_without_git(self) -> None:
        self.write(NEW)
        self.without_git()
        for script in (answer, query):
            with self.subTest(script=script.__name__):
                said = self.ok(script, "refund", "--kb", self.kb)
                self.assertIn(NEW, said)
                self.assertIn("last checked just now", said)
        self.assertIn("원본이 바뀌었습니다", self.ok(answer, "refund", "--kb", self.kb))

    def test_a_repository_is_not_read_as_a_plain_folder(self) -> None:
        subprocess.run(["git", "init", "-q", str(self.notes)], check=True, env=git_env())
        self.write(NEW)
        self.without_git()
        for script in (answer, query):
            with self.subTest(script=script.__name__):
                code, said = run(script, "refund", "--kb", self.kb)
                self.assertNotEqual(code, 0)
                self.assertIn("git is not on PATH", said)
                self.assertNotIn(NEW, said)
        with self.assertRaisesRegex(SourceUnreachableError, "lies in a repository"):
            GitVersionControl().versions(Source(name="notes", kind="doc", location=str(self.notes), main_branch=None, settings_json="{}"), "b.md")

    def test_a_folder_that_is_away_is_unchecked_and_no_traceback(self) -> None:
        """The folder itself or the one above it, with and without git, for a plain folder and one in a repository."""
        above = self.tmp / "above"
        above.mkdir()
        (above / "other").mkdir()
        (above / "other" / "c.md").write_text("# Delivery\n\nA delivery takes four days.\n", encoding="utf-8")
        for name, place in (("other", "../above/other"), ("stays", "../stays")):
            (self.tmp / "stays").mkdir(exist_ok=True)
            (self.tmp / "stays" / "d.md").write_text("# Visit\n\nA visit takes an hour.\n", encoding="utf-8")
            self.ok(add_source, name, place, "--kind", "doc", "--kb", self.kb)
        self.ok(ingest, "--kb", self.kb)
        self.ok(build, "--kb", self.kb)
        self.ok(answer, "refund", "--kb", self.kb)  # each source was looked at a moment ago
        self.notes.rename(self.tmp / "notes-away")
        above.rename(self.tmp / "above-away")
        for git_is_here in (True, False):
            if not git_is_here:
                self.without_git()
            for script in (answer, query):
                for word in ("refund", "delivery", "visit"):
                    with self.subTest(script=script.__name__, word=word, git=git_is_here):
                        said = self.ok(script, word, "--kb", self.kb)
                        self.assertNotIn("Traceback", said)
                        unread = next(line for line in said.splitlines() if "notes" in line and "other" in line)
                        self.assertNotIn("just now", unread.replace("stays from this machine, last checked just now", ""))
                        self.assertIn("stays from this machine, last checked just now", said)

    def test_a_folder_that_is_away_and_was_not_looked_at_before_is_named_in_one_line(self) -> None:
        shutil.rmtree(self.tmp / "kb" / ".state", ignore_errors=True)
        self.notes.rename(self.tmp / "notes-away")
        for script in (answer, query):
            with self.subTest(script=script.__name__):
                code, said = run(script, "refund", "--kb", self.kb)
                self.assertEqual(code, 1)
                self.assertEqual(len(said.strip().splitlines()), 1, said)
                self.assertIn("source 'notes': source path missing", said)


if __name__ == "__main__":
    unittest.main()
