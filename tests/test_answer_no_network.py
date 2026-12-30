"""Offline answers use the snapshot already fetched on this machine."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from kagkit.adapters.vcs.worktree_snapshot import GitWorktreeSnapshotter
from kagkit.application.fetch_uc import STAMP
from kagkit.adapters.fs import LocalFS
from tests.test_fresh_read import GitKBCase, git


class AnswerWithoutNetwork(GitKBCase):
    def test_three_questions_use_only_fetched_refs(self) -> None:
        self.register()
        requests: list[str] = []

        class Receiver(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                requests.append(self.path)
                self.send_response(404)
                self.end_headers()

            def log_message(self, format: str, *args: object) -> None:
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as remote:
            serving = threading.Thread(target=remote.serve_forever, daemon=True)
            serving.start()
            try:
                git(self.user, "remote", "set-url", "origin", f"http://127.0.0.1:{remote.server_port}/repo.git")
                guide = self.user / "docs" / "guide.md"
                guide.write_text("# Refund rule\n\nThe refund window is twenty days.\n", encoding="utf-8")
                git(self.user, "add", "docs/guide.md")
                git(self.user, "commit", "-qm", "local change")
                guide.write_text("# Refund rule\n\nThe refund window is seven days.\n", encoding="utf-8")
                with mock.patch.object(GitWorktreeSnapshotter, "pull_kb_repo", side_effect=AssertionError("pull in offline mode")):
                    for question, options in (
                        ("refund window", ("--sync", "manual")),
                        ("refund rule", ("--offline",)),
                        ("how long is the refund window?", ("--offline", "--sync", "manual")),
                    ):
                        with self.subTest(question=question):
                            cp = self.cli("answer", question, "--debug", *options)
                            self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
                            self.assertIn("thirty days", cp.stdout)
                            self.assertNotIn("twenty days", cp.stdout)
                            self.assertNotIn("seven days", cp.stdout)
                            self.assertEqual(cp.stderr.count("DEBUG answer network: disabled"), 1)
                    self.assertEqual(requests, [])
                    interface = LocalFS(self.tmp)
                    interface.write_note(str(self.kb), STAMP, dict.fromkeys(("app", "guide"), "2000-01-01T00:00:00+00:00"))
                    cp = self.cli("answer", "refund window", "--offline")
                    self.assertIn("WARN answer", cp.stderr)
                    self.assertIn("fetch", cp.stderr)
                    self.assertEqual(requests, [])
                    git(self.user, "update-ref", "-d", "refs/remotes/origin/main")
                    cp = self.cli("answer", "refund window", "--offline")
                    self.assertEqual(cp.returncode, 4, cp.stdout + cp.stderr)
                    self.assertEqual(requests, [])
                    self.assert_no_leftovers()
            finally:
                remote.shutdown()
                serving.join()
