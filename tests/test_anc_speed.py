"""Tests for anc fast startup, conditional git_facts invalidation, and lightweight peer item counts."""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters import peer_folder  # noqa: E402
from kagkit.adapters.peers import read_identity  # noqa: E402
from kagkit.adapters.program import shim_is_safe, shim_target  # noqa: E402
from kagkit.adapters.vcs import git_env, git_facts  # noqa: E402
from kagkit.adapters.vcs.worktree_snapshot import GitWorktreeSnapshotter  # noqa: E402
from kagkit.application.removal_uc import delete_rows  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402
from kagkit.domain.peers import ListedKB  # noqa: E402
from scripts import anc, init  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from tests.living_codec import plant_rows  # noqa: E402


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "T",
            "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "T",
            "GIT_COMMITTER_EMAIL": "t@example.invalid",
        },
    )


class AncDispatchAndShimTest(unittest.TestCase):
    def test_in_process_dispatch_avoids_subprocess_and_restores_argv(self) -> None:
        out = io.StringIO()
        seen_argv: list[list[str]] = []

        def fake_main(argv: list[str] | None = None) -> int:
            seen_argv.append(list(sys.argv))
            print(f"ok:{argv}")
            return 0

        fake_mod = SimpleNamespace(main=fake_main)
        before = list(sys.argv)
        with (
            mock.patch.object(anc.parser_packages, "start_plain", return_value=None),
            mock.patch.object(anc.importlib, "import_module", return_value=fake_mod),
            mock.patch.object(anc.subprocess, "run", side_effect=AssertionError("subprocess should not run")),
            contextlib.redirect_stdout(out),
        ):
            code = anc.main(["default"])
        self.assertEqual((code, out.getvalue().strip()), (0, "ok:[]"))
        self.assertEqual(sys.argv, before)
        self.assertEqual(seen_argv, [[str(ROOT / "scripts" / "default.py")]])

        def exiting_main(argv: list[str] | None = None) -> int:
            raise SystemExit(2)

        with (
            mock.patch.object(anc.parser_packages, "start_plain", return_value=None),
            mock.patch.object(anc.importlib, "import_module", return_value=SimpleNamespace(main=exiting_main)),
            mock.patch.object(anc.subprocess, "run", side_effect=AssertionError("subprocess should not run")),
        ):
            code = anc.main(["default", "--none"])
        self.assertEqual(code, 2)
        self.assertEqual(sys.argv, before)

    def test_shim_text_includes_direct_python_fast_paths_and_stays_safe(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        clone = tmp / "clone"
        (clone / ".git").mkdir(parents=True)
        (clone / "uv.lock").write_text("lock", encoding="utf-8")
        with mock.patch.object(anc, "ROOT", clone), mock.patch.object(anc.parser_packages, "kind_of", return_value="clone"):
            posix_clone = anc._shim_text(False)
            win_clone = anc._shim_text(True)
        self.assertIn(".venv/bin/python", posix_clone.replace("\\", "/"))  # Windows writes the path in its own way
        self.assertNotIn("UV_PROJECT_ENVIRONMENT=", posix_clone)
        self.assertIn(r".venv\Scripts\python.exe", win_clone)
        shim = tmp / "anc"
        shim.write_text(posix_clone, encoding="utf-8")
        self.assertTrue(shim_is_safe(shim))
        self.assertEqual(shim_target(shim), str(clone))

        copy_root = tmp / "ver" / "0.9.0"
        copy_root.mkdir(parents=True)
        (copy_root / "uv.lock").write_text("lock", encoding="utf-8")
        with mock.patch.object(anc, "ROOT", copy_root), mock.patch.object(anc.parser_packages, "kind_of", return_value="copy"):
            posix_copy = anc._shim_text(False)
            win_copy = anc._shim_text(True)
        self.assertIn("complete", posix_copy)
        self.assertIn("bin/python", posix_copy.replace("\\", "/"))
        self.assertIn("complete", win_copy)
        self.assertIn(r"Scripts\python.exe", win_copy)
        copy_shim = tmp / "anc-copy"
        copy_shim.write_text(posix_copy, encoding="utf-8")
        self.assertTrue(shim_is_safe(copy_shim))
        self.assertEqual(shim_target(copy_shim), str(copy_root))

    @unittest.skipIf(os.name == "nt", "POSIX scripts/anc launcher")
    def test_scripts_anc_uses_cached_parser_python_without_calling_uv(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        prog = tmp / "plugin"
        shutil.copytree(ROOT / "scripts", prog / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "kagkit", prog / "kagkit", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / "uv.lock", prog / "uv.lock")
        lock_hash = hashlib.sha256((prog / "uv.lock").read_bytes()).hexdigest()[:12]
        cache = tmp / "cache"
        env_dir = cache / f"parsers-{lock_hash}"
        (env_dir / "bin").mkdir(parents=True)
        (env_dir / "complete").write_text("", encoding="utf-8")
        py_wrap = env_dir / "bin" / "python"
        py_wrap.write_text(f"#!/bin/sh\nexec '{sys.executable}' \"$@\"\n", encoding="utf-8")
        py_wrap.chmod(0o755)
        bin_dir = tmp / "bin"
        bin_dir.mkdir()
        marker = tmp / "uv-was-called"
        fake_uv = bin_dir / "uv"
        fake_uv.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n", encoding="utf-8")
        fake_uv.chmod(0o755)
        env = {"PATH": str(bin_dir), "HOME": str(tmp / "home"), "KAG_CACHE_DIR": str(cache)}
        done = subprocess.run(
            ["/bin/sh", str(prog / "scripts" / "anc"), "--version"],
            cwd=tmp,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("AnchorWiki ", done.stdout)
        self.assertFalse(marker.exists(), "uv should not be invoked when cached parser venv is ready")


class GitFactsReuseTest(unittest.TestCase):
    def test_prepare_without_fetch_keeps_git_facts_and_warms_repo_top(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        repo = tmp / "repo"
        (repo / "kb").mkdir(parents=True)
        (repo / "docs").mkdir(parents=True)
        (repo / "docs" / "a.md").write_text("hi\n", encoding="utf-8")
        _git(repo, "init", "-q", "-b", "main")
        _git(repo, "add", ".")
        _git(repo, "commit", "-qm", "init")

        real_run = subprocess.run
        config_calls: list[str] = []

        def counting_run(argv, *rest, **kw):
            if isinstance(argv, (list, tuple)) and "config" in argv and "--list" in argv:
                config_calls.append(str(kw.get("cwd", "")))
            return real_run(argv, *rest, **kw)

        snap = GitWorktreeSnapshotter(lambda _msg: None)
        self.addCleanup(snap.close)
        with git_facts.command_scope(), mock.patch("subprocess.run", counting_run):
            snap.prepare(str(repo / "kb"), [(str(repo / "docs"), None)])
            # Examining repo/kb and repo/docs should warm repo top itself without re-running config --list.
            git_env.repository_at(repo)
            snap.snapshot("docs", str(repo / "docs"), None, kb_dir=str(repo / "kb"), require_path=True)
        self.assertEqual(len(config_calls), 1, f"expected 1 config --list call, got {config_calls}")

    def test_prepare_forgets_git_facts_when_refs_move(self) -> None:
        snap = GitWorktreeSnapshotter(lambda _msg: None)
        snap._refs_moved = True
        with git_facts.command_scope():
            git_facts.know(("dummy", "k"), "v")
            self.assertTrue(git_facts.known(("dummy", "k")))
            snap.prepare(str(Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()), [])
            self.assertFalse(git_facts.known(("dummy", "k")))
            self.assertFalse(snap._refs_moved)


class PeerCountFolderTest(unittest.TestCase):
    def _make_kb(self, root: Path, name: str) -> ListedKB:
        kb = root / name
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(init.main(["--pack", "packs/code-repo", "--name", name, "--visibility", "private", "--kb", str(kb)]), 0)
        who = read_identity(kb)
        return ListedKB(name, str(kb), who.id, False)

    def test_count_folder_matches_read_folder_and_skips_unused_tables(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        entry = self._make_kb(tmp, "demo")
        kb = Path(entry.path)
        rows = Rows.empty()
        rows.set_table(
            "node",
            [
                {"id": "rule.live", "type": "rule", "label": "live", "summary": "", "attrs_json": "{}", "origin": "manual", "confidence": "heuristic"},
                {"id": "rule.gone", "type": "rule", "label": "gone", "summary": "", "attrs_json": "{}", "origin": "manual", "confidence": "heuristic"},
                {"id": "gap.1", "type": "gap", "label": "g", "summary": "", "attrs_json": "{}", "origin": "manual", "confidence": "heuristic"},
                {"id": "standin.1", "type": "rule", "label": "s", "summary": "", "attrs_json": "{}", "origin": "manual", "confidence": "heuristic"},
            ],
        )
        rows.set_table(
            "source",
            [{"name": "s", "kind": "doc", "location": "../docs", "main_branch": None, "settings_json": "{}"}],
        )
        plant_rows(kb / "dumps", rows)
        ctx = load_kb_context(str(kb), sources="skip")
        removed = delete_rows(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.clock, ["node:rule.gone"], reason="test", apply=True)
        self.assertEqual(removed.error, "")

        # Confirm count matches read_folder on real data.
        expected = peer_folder.read_folder(entry)
        opened: list[str] = []
        real_bytes = peer_folder._bytes_of

        def watched(kb_path: Path, name: str, limit: int) -> bytes:
            opened.append(name)
            return real_bytes(kb_path, name, limit)

        with mock.patch.object(peer_folder, "_bytes_of", watched):
            count, problem = peer_folder.count_folder(entry)
        self.assertEqual(problem, "")
        self.assertEqual(count, len(expected.items))
        for skipped in ("evidence.sql", "review.sql", "source.sql", "row_time.sql"):
            self.assertNotIn(skipped, opened)

        # Empty KB.
        empty = self._make_kb(tmp, "empty")
        self.assertEqual(peer_folder.count_folder(empty), (0, peer_folder.EMPTY))

        # KB whose only node was deleted (empty node.sql, non-empty deleted_row.sql).
        only_deleted = self._make_kb(tmp, "only-deleted")
        od_kb = Path(only_deleted.path)
        od_rows = Rows.empty()
        od_rows.set_table(
            "node",
            [{"id": "rule.solo", "type": "rule", "label": "solo", "summary": "", "attrs_json": "{}", "origin": "manual", "confidence": "heuristic"}],
        )
        plant_rows(od_kb / "dumps", od_rows)
        od_ctx = load_kb_context(str(od_kb), sources="skip")
        od_removed = delete_rows(od_ctx.codec, str(od_ctx.dump_dir), od_ctx.pack, od_ctx.clock, ["node:rule.solo"], reason="gone", apply=True)
        self.assertEqual(od_removed.error, "")
        (od_kb / "dumps" / "node.sql").write_text("", encoding="utf-8")
        self.assertEqual(peer_folder.count_folder(only_deleted), (0, ""))

        # Corrupt node.sql.
        (kb / "dumps" / "node.sql").write_text("NOT SQL\n", encoding="utf-8")
        self.assertTrue(peer_folder.count_folder(entry)[1])

        # Unfinished journal.
        waiting = kb / ".state" / "dumps-journal"
        waiting.mkdir(parents=True)
        (waiting / "COMMIT").write_text("node.sql", encoding="utf-8")
        self.assertIn("not finished", peer_folder.count_folder(entry)[1])


if __name__ == "__main__":
    unittest.main()
