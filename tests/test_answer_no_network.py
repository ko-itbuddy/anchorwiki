"""Offline answers use the snapshot already fetched on this machine."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from gungye_wiki.adapters import debug_log
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.vcs.worktree_snapshot import GitWorktreeSnapshotter
from gungye_wiki.application.fetch_uc import STAMP
from tests.hosted import HOST
from tests.test_fresh_read import CODE_V1, GitKBCase, commit_push, git


@contextmanager
def counting_remote() -> Iterator[tuple[str, list[str]]]:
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
            yield f"http://127.0.0.1:{remote.server_port}/repo.git", requests
        finally:
            remote.shutdown()
            serving.join()


class AnswerWithoutNetwork(GitKBCase):
    def test_three_questions_use_only_fetched_refs(self) -> None:
        self.register()
        self.enterContext(mock.patch.dict(os.environ, {"GUNGYE_WIKI_CACHE_DIR": str(self.tmp / "cache")}))
        os.environ.pop(debug_log.VARIABLE, None)
        with counting_remote() as (address, requests):
            git(self.user, "remote", "set-url", "origin", address)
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
                        before = len(debug_log.read_log())
                        cp = self.cli("answer", question, "--debug", *options)
                        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
                        self.assertIn("thirty days", cp.stdout)
                        self.assertNotIn("twenty days", cp.stdout)
                        self.assertNotIn("seven days", cp.stdout)
                        self.assertNotIn("DEBUG answer network:", cp.stderr)
                        records = debug_log.read_log()[before:]
                        self.assertEqual([record["command"] for record in records], ["answer"])
                        self.assertEqual(records[0]["counts"]["network"], 0)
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

    def test_partial_clone_with_missing_blob_stays_offline(self) -> None:
        self.register()
        old = git(self.author, "rev-parse", "HEAD")
        missing = git(self.author, "rev-parse", f"{old}:code/app.py")
        commit_push(self.author, {"code/app.py": CODE_V1 + "\n# new version\n"}, "new version")
        git(self.remote, "config", "uploadpack.allowFilter", "true")
        self.user.rename(self.tmp / "full-clone")
        git(self.tmp, "clone", "--quiet", "--filter=blob:none", f"{HOST}remote.git", str(self.user))
        self.assertIn(f"?{missing}", git(self.user, "rev-list", "--objects", "--all", "--missing=print").splitlines())

        with counting_remote() as (address, requests):
            git(self.user, "remote", "set-url", "origin", address)
            for options in (("--sync", "manual"), ("--offline",)):
                with self.subTest(options=options):
                    cp = self.cli("answer", "apply_refund", *options)
                    self.assertEqual(requests, [])
                    self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
                    self.assertIn("apply_refund", cp.stdout)
                    self.assertIn("읽기 오류", cp.stdout)
                    self.assertIn(f"{old}:code/app.py", cp.stdout)
            self.assert_no_leftovers()
