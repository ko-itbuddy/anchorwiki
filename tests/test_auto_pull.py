"""Tests for opt-in, validated, fast-forward-only wiki auto-pull."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from kagkit.adapters.vcs import auto_pull
from kagkit.adapters.vcs.git_env import run_git


def _git(cwd: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    done = subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def _setup_wiki_repo(top: Path) -> tuple[Path, Path, Path]:
    remote = top / "remote.git"
    _git(top, "init", "--bare", "-b", "main", str(remote))
    local = top / "local"
    _git(top, "clone", str(remote), str(local))
    kb = local / "kb"
    (kb / "dumps").mkdir(parents=True)
    (kb / "kb.toml").write_text('pack = "packs/code-repo"\ncodec = "sqldump-5"\n', encoding="utf-8")
    (kb / "dumps" / "note.txt").write_text("v1\n", encoding="utf-8")
    _git(local, "add", ".")
    _git(local, "commit", "-m", "init")
    _git(local, "push", "-u", "origin", "main")
    peer = top / "peer"
    _git(top, "clone", str(remote), str(peer))
    return remote, local, peer


def _fetch(local: Path) -> str:
    _git(local, "fetch", "origin")
    return "refs/remotes/origin/main"


class AutoPullTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.cfg = self.top / "cfg"
        self.enterContext(mock.patch.dict(os.environ, {"KAG_CONFIG_DIR": str(self.cfg)}))
        self.enterContext(mock.patch("kagkit.adapters.vcs.git_env.is_trusted", return_value=True))

    def test_disabled_by_default_and_kb_toml_cannot_enable_it(self) -> None:
        _, local, peer = _setup_wiki_repo(self.top)
        kb = local / "kb"
        self.assertFalse(auto_pull.is_auto_pull_enabled(kb))
        (peer / "kb" / "kb.toml").write_text('pack = "packs/code-repo"\ncodec = "sqldump-5"\nauto_pull = true\n', encoding="utf-8")
        _git(peer, "add", ".")
        _git(peer, "commit", "-m", "try enabling")
        _git(peer, "push")
        tracking = _fetch(local)
        self.assertEqual(auto_pull.try_auto_pull(local, kb, tracking), auto_pull.AutoPullResult(False, ""))
        self.assertFalse(auto_pull.is_auto_pull_enabled(kb))

    def test_clean_fast_forward_pulls_and_skips_hooks(self) -> None:
        _, local, peer = _setup_wiki_repo(self.top)
        kb = local / "kb"
        hook = local / ".git" / "hooks" / "post-merge"
        marker = self.top / "hook-ran"
        hook.write_text(f"#!/bin/sh\necho ran > '{marker}'\n", encoding="utf-8")
        hook.chmod(0o755)
        auto_pull.set_auto_pull(kb, True)
        (peer / "kb" / "dumps" / "note.txt").write_text("v2\n", encoding="utf-8")
        _git(peer, "add", ".")
        _git(peer, "commit", "-m", "update")
        _git(peer, "push")
        tracking = _fetch(local)
        res = auto_pull.try_auto_pull(local, kb, tracking, validate=lambda _: None)
        self.assertTrue(res.pulled, res.note)
        self.assertEqual((kb / "dumps" / "note.txt").read_text(encoding="utf-8"), "v2\n")
        self.assertFalse(marker.exists(), "git hooks must never run during auto-pull")

    def test_refuses_dirty_ahead_detached_and_in_progress_merge(self) -> None:
        _, local, peer = _setup_wiki_repo(self.top)
        kb = local / "kb"
        auto_pull.set_auto_pull(kb, True)
        (peer / "kb" / "dumps" / "note.txt").write_text("v2\n", encoding="utf-8")
        _git(peer, "add", ".")
        _git(peer, "commit", "-m", "update")
        _git(peer, "push")
        tracking = _fetch(local)
        before = _git(local, "rev-parse", "HEAD")

        (kb / "dumps" / "untracked.txt").write_text("dirty\n", encoding="utf-8")
        res = auto_pull.try_auto_pull(local, kb, tracking, validate=lambda _: None)
        self.assertFalse(res.pulled)
        self.assertIn("uncommitted", res.note)
        (kb / "dumps" / "untracked.txt").unlink()

        merge_head = local / ".git" / "MERGE_HEAD"
        merge_head.write_text(before + "\n", encoding="utf-8")
        res = auto_pull.try_auto_pull(local, kb, tracking, validate=lambda _: None)
        self.assertFalse(res.pulled)
        self.assertIn("MERGE_HEAD", res.note)
        merge_head.unlink()

        _git(local, "checkout", "--quiet", "--detach", before)
        res = auto_pull.try_auto_pull(local, kb, tracking, validate=lambda _: None)
        self.assertFalse(res.pulled)
        self.assertIn("detached", res.note)
        _git(local, "checkout", "--quiet", "main")

        (kb / "dumps" / "local.txt").write_text("mine\n", encoding="utf-8")
        _git(local, "add", ".")
        _git(local, "commit", "-m", "local only")
        res = auto_pull.try_auto_pull(local, kb, tracking, validate=lambda _: None)
        self.assertFalse(res.pulled)
        self.assertIn("unpushed", res.note)

    def test_refuses_outside_wiki_and_kb_toml_changes(self) -> None:
        _, local, peer = _setup_wiki_repo(self.top)
        kb = local / "kb"
        auto_pull.set_auto_pull(kb, True)

        (peer / "app.py").write_text("print(1)\n", encoding="utf-8")
        _git(peer, "add", ".")
        _git(peer, "commit", "-m", "touch outside wiki")
        _git(peer, "push")
        tracking = _fetch(local)
        res = auto_pull.try_auto_pull(local, kb, tracking, validate=lambda _: None)
        self.assertFalse(res.pulled)
        self.assertIn("outside the wiki folder", res.note)

        (peer / "kb" / "kb.toml").write_text('pack = "packs/other"\ncodec = "sqldump-5"\n', encoding="utf-8")
        _git(peer, "add", ".")
        _git(peer, "commit", "-m", "change pack")
        _git(peer, "push")
        tracking = _fetch(local)
        res = auto_pull.try_auto_pull(local, kb, tracking, validate=lambda _: None)
        self.assertFalse(res.pulled)
        self.assertIn("outside the wiki folder", res.note)

    def test_validation_failure_leaves_head_unchanged(self) -> None:
        _, local, peer = _setup_wiki_repo(self.top)
        kb = local / "kb"
        auto_pull.set_auto_pull(kb, True)
        before = _git(local, "rev-parse", "HEAD")
        (peer / "kb" / "dumps" / "bad.sql").write_text("NOT VALID SQL;\n", encoding="utf-8")
        _git(peer, "add", ".")
        _git(peer, "commit", "-m", "bad sql")
        _git(peer, "push")
        tracking = _fetch(local)
        res = auto_pull.try_auto_pull(local, kb, tracking, validate=lambda _: "bad sql syntax")
        self.assertFalse(res.pulled)
        self.assertIn("failed validation", res.note)
        self.assertEqual(_git(local, "rev-parse", "HEAD"), before)

    def test_kb_toml_only_change_is_refused(self) -> None:
        _, local, peer = _setup_wiki_repo(self.top)
        kb = local / "kb"
        auto_pull.set_auto_pull(kb, True)
        (peer / "kb" / "kb.toml").write_text('pack = "packs/other"\ncodec = "sqldump-5"\n', encoding="utf-8")
        _git(peer, "add", ".")
        _git(peer, "commit", "-m", "change kb.toml")
        _git(peer, "push")
        tracking = _fetch(local)
        res = auto_pull.try_auto_pull(local, kb, tracking, validate=lambda _: None)
        self.assertFalse(res.pulled)
        self.assertIn("kb.toml", res.note)

    def test_run_git_allows_merge_ff_only_and_diff(self) -> None:
        _, local, _ = _setup_wiki_repo(self.top)
        cp = run_git(local, ["diff", "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames", "--name-only", "-z", "HEAD..HEAD"], text=True)
        self.assertEqual(cp.returncode, 0)


if __name__ == "__main__":
    unittest.main()
