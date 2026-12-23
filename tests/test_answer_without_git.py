"""Plain folders without git: the answer still compares them, and says so. What needs git is refused in one line."""

from __future__ import annotations

import os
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


if __name__ == "__main__":
    unittest.main()
