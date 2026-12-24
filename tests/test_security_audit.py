"""What the security look reads, on a made-up repository. Every token here is invented and put together from parts."""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from scripts import security_audit

TOKEN = "gh" + "p_" + "Example0" * 5


class AuditTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name).resolve() / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Example Person")
        self.git("config", "user.email", "person@example.org")
        self.git("config", "core.autocrlf", "false")
        self.enterContext(mock.patch.object(security_audit, "ROOT", self.repo))
        self.commit("feat: the beginning", "first\n")

    def git(self, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, encoding="utf-8").stdout

    def commit(self, message: str, text: str) -> str:
        (self.repo / "notes.txt").write_bytes(text.encode("utf-8"))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("log", "-1", "--format=%H").strip()[:12]

    def look(self, code: int, *args: str) -> dict:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            got = security_audit.main(list(args))
        self.assertNotIn(TOKEN, out.getvalue())
        self.assertEqual(got, code, out.getvalue())
        return json.loads(out.getvalue())

    def test_a_token_only_in_a_commit_message_is_found(self) -> None:
        for place, message in (("subject", f"fix: use {TOKEN}"), ("body", f"fix: a login\n\nTried with\n{TOKEN}\n")):
            with self.subTest(place):
                found = self.commit(message, f"{place}\n")
                self.commit("docs: a later commit", "later\n")
                report = self.look(1, "--include-git-history")
                self.assertIn({"target": f"commit-message:{found}", "kind": "github_token"}, report["findings"])
                self.assertNotIn({"target": f"commit:{found}", "kind": "github_token"}, report["findings"])

    def test_every_added_line_is_read(self) -> None:
        for name, text in (("a form feed", f"a\x0c{TOKEN}\n"), ("a line separator", f"a\u2028{TOKEN}\n"), ("a return", f"a\r{TOKEN}\n"), ("two signs", f"++{TOKEN}\n")):
            with self.subTest(name):
                found = self.commit(f"docs: {name}", text)
                self.commit("docs: a later commit", f"{name}\n")
                self.assertIn({"target": f"commit:{found[:7]}", "kind": "github_token"}, self.look(1, "--include-git-history")["findings"])

    def test_a_line_written_while_merging_is_read(self) -> None:
        self.git("switch", "-q", "-c", "feat/other")
        self.commit("docs: there", "there\n")
        self.git("switch", "-q", "main")
        self.commit("docs: here", "here\n")
        subprocess.run(["git", "merge", "-q", "feat/other"], cwd=self.repo, capture_output=True, check=False)
        found = self.commit("docs: both", f"{TOKEN}\n")
        self.commit("docs: a later commit", "later\n")
        self.assertEqual(self.look(1, "--include-git-history")["findings"], [{"target": f"commit:{found[:7]}", "kind": "github_token"}])

    def test_a_message_on_another_branch_is_read_too(self) -> None:
        self.git("switch", "-q", "-c", "feat/other")
        found = self.commit(f"fix: use {TOKEN}", "other\n")
        self.git("switch", "-q", "main")
        report = self.look(1, "--include-git-history")
        self.assertEqual(report["findings"], [{"target": f"commit-message:{found}", "kind": "github_token"}])

    def test_a_clean_history_passes_and_every_commit_is_counted(self) -> None:
        self.commit("docs: say __COMMIT__ in a message\n\n__COMMIT__ again", "second\n")
        report = self.look(0, "--include-git-history")
        self.assertEqual((report["findings"], report["commits_scanned"]), ([], 2))

    def test_messages_are_history_and_wait_for_the_flag(self) -> None:
        self.commit(f"fix: use {TOKEN}", "second\n")
        self.look(0)

    def test_messages_that_cannot_be_read_are_no_pass(self) -> None:
        real = security_audit.run_git
        answers = {
            "git fails": subprocess.CompletedProcess([], 128, stdout=b"", stderr=b"fatal"),
            "a commit is not there": subprocess.CompletedProcess([], 0, stdout=b"0" * 40 + b" missing\n", stderr=b""),
            "the answer breaks off": subprocess.CompletedProcess([], 0, stdout=b"", stderr=b""),
            "a message breaks off": subprocess.CompletedProcess([], 0, stdout=self.git("log", "-1", "--format=%H").strip().encode() + b" commit 900\ntree", stderr=b""),
        }
        for name, answer in answers.items():
            def broken(cwd: Path, cmd: list[str], **kw: object) -> subprocess.CompletedProcess:
                return answer if cmd[0] == "cat-file" else real(cwd, cmd, **kw)

            with self.subTest(name), mock.patch.object(security_audit, "run_git", side_effect=broken):
                self.assertFalse(self.look(2, "--include-git-history")["ok"])


if __name__ == "__main__":
    unittest.main()
