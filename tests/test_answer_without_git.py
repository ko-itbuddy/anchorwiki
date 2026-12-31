"""Plain folders without git: the answer still compares them, and says so. What needs git is refused in one line."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.fs import within_reach
from gungye_wiki.adapters.vcs.git_env import git_env
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl
from gungye_wiki.domain.model import Source, SourceUnreachableError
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

    def looked_long_ago(self) -> None:
        stamp = self.tmp / "kb" / ".state" / "fetch-stamp.json"
        stamp.write_text(json.dumps(dict.fromkeys(json.loads(stamp.read_text("utf-8")), "2020-01-01T00:00:00+00:00")), encoding="utf-8")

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
                self.assertRegex(said, r"git(\.exe)? is not on PATH")
                self.assertNotIn(NEW, said)
        with self.assertRaisesRegex(SourceUnreachableError, "lies in a repository"):
            GitVersionControl().versions(Source(name="notes", kind="doc", location=str(self.notes), main_branch=None, settings_json="{}"), "b.md")

    def test_a_folder_that_is_away_leaves_the_others_answered(self) -> None:
        """Away with the folder above it, away alone, or closed; looked at a moment ago or not; with and without git."""
        for name, text in (("above/other", "A delivery takes four days."), ("closed", "A harbour has a crane."), ("stays", "A visit takes an hour.")):
            (self.tmp / name).mkdir(parents=True)
            (self.tmp / name / "c.md").write_text(f"# Rule\n\n{text}\n", encoding="utf-8")
            self.ok(add_source, Path(name).name, f"../{name}", "--kind", "doc", "--kb", self.kb)
        self.ok(ingest, "--kb", self.kb)
        self.ok(build, "--kb", self.kb)
        self.ok(answer, "refund", "--kb", self.kb)
        self.notes.rename(self.tmp / "notes-away")
        (self.tmp / "above").rename(self.tmp / "above-away")
        away = ["notes", "other"]
        if hasattr(os, "getuid") and os.getuid() != 0:
            (self.tmp / "closed").chmod(0)
            self.addCleanup((self.tmp / "closed").chmod, 0o755)
            away.append("closed")
        for git_is_here in (True, False):
            if not git_is_here:
                self.without_git()
            for long_ago in (False, True):
                for script in (answer, query):
                    if long_ago:
                        self.looked_long_ago()
                    with self.subTest(script=script.__name__, git=git_is_here, long_ago=long_ago):
                        said = self.ok(script, "visit takes", "--sync", "auto", "--kb", self.kb)
                        self.assertIn("A visit takes an hour.", said)
                        self.assertIn("stays from this machine, last checked just now", said)
                        unread = next(line for line in said.splitlines() if "읽지 못한 원본" in line or "not read:" in line)
                        for name in away:
                            why = r" \(this computer does not allow opening its folder; check the permissions of the folder\)" if name == "closed" else ""
                            self.assertRegex(unread, rf"\b{name}{why}, last read ")
                            self.assertNotIn(f"{name} from this machine", said)
                        self.assertNotIn("사라진", self.ok(answer, "refund delivery crane", "--kb", self.kb))

    def test_only_what_nobody_can_read_counts_as_away(self) -> None:
        """A folder that can still be entered may hide the .git that says whose state counts."""
        if not hasattr(os, "getuid") or os.getuid() == 0:
            self.skipTest("needs permissions that bind this user")
        self.addCleanup(self.notes.chmod, 0o755)
        for mode, here in ((0o755, True), (0o500, True), (0o400, True), (0o100, True), (0, False)):
            self.notes.chmod(mode)
            with self.subTest(mode=oct(mode)):
                self.assertEqual(within_reach(self.notes), here)
        self.assertFalse(within_reach(self.notes / "b.md"))
        self.assertFalse(within_reach(self.tmp / "nowhere" / "at" / "all"))

    def test_when_every_folder_is_away_nothing_is_called_checked_or_gone(self) -> None:
        self.ok(answer, "refund", "--kb", self.kb)
        self.notes.rename(self.tmp / "notes-away")
        for script in (answer, query):
            self.looked_long_ago()
            with self.subTest(script=script.__name__):
                said = self.ok(script, "refund", "--sync", "auto", "--kb", self.kb)
                self.assertRegex(said, "(읽지 못한 원본|not read): notes, last read [0-9]+ days ago")
                self.assertNotIn("last checked", said)
                self.assertNotIn("사라진", said)


if __name__ == "__main__":
    unittest.main()
