"""Tests for opt-in local document auto-commit without bypassing hooks or signing."""

from __future__ import annotations

import io
import os
import subprocess
import tempfile
import tomllib
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.clock import SystemClock
from gungye_wiki.adapters.codec.sqldump import SqlDumpCodec
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.store.first import RowsFirst
from gungye_wiki.adapters.store.living_codec import LivingCodec
from gungye_wiki.adapters.vcs import auto_commit
from gungye_wiki.ports.rows import Why
from scripts import update

ROOT = Path(__file__).resolve().parents[1]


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


def _init_repo(top: Path, name: str = "repo") -> tuple[Path, Path]:
    repo = top / name
    notes = repo / "notes"
    notes.mkdir(parents=True)
    (repo / ".gitignore").write_text("ignored.md\n", encoding="utf-8")
    (notes / "a.md").write_text("# v1\n", encoding="utf-8")
    (repo / "outside.txt").write_text("orig\n", encoding="utf-8")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.name", "t")
    _git(repo, "config", "user.email", "t@example.invalid")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "init")
    return repo, notes


def _write_source_kb(kb: Path, source_folder: Path) -> None:
    kb.mkdir(parents=True, exist_ok=True)
    (kb / "dumps").mkdir(exist_ok=True)
    (kb / "kb.toml").write_text('pack = "packs/code-repo"\nstore = "sqlite"\ncodec = "sqldump-5"\n', encoding="utf-8")
    (kb / ".gitignore").write_text(".state/\nkb.db\nkb.db-*\n", encoding="utf-8")
    pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
    clock = SystemClock()
    codec = LivingCodec(SqlDumpCodec("sqldump-5", clock=clock), RowsFirst(lambda: None, pack), clock)
    with codec.change(str(kb / "dumps")) as unit:
        unit.put(
            "source",
            [{
                "name": "docs",
                "kind": "doc",
                "location": str(source_folder),
                "main_branch": "main",
                "settings_json": "{}",
            }],
        )
        refused = unit.keep(Why(whole=True))
    if refused:
        raise AssertionError(f"failed to write source row: {refused}")


class AutoCommitTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.cfg = self.top / "cfg"
        self.cache = self.top / "cache"
        self.enterContext(mock.patch.dict(os.environ, {"GUNGYE_WIKI_CONFIG_DIR": str(self.cfg), "GUNGYE_WIKI_CACHE_DIR": str(self.cache)}))
        self.enterContext(mock.patch("gungye_wiki.adapters.vcs.git_env.is_trusted", return_value=True))

    def test_disabled_by_default(self) -> None:
        repo, notes = _init_repo(self.top)
        (notes / "a.md").write_text("# v2\n", encoding="utf-8")
        res = auto_commit.auto_commit_folder(repo, notes)
        self.assertFalse(res.committed)
        self.assertIn("disabled", res.reason)

    def test_commits_only_folder_docs_and_keeps_outside_staging(self) -> None:
        repo, notes = _init_repo(self.top)
        auto_commit.set_auto_commit(repo, notes, True)
        (repo / "outside.txt").write_text("staged outside\n", encoding="utf-8")
        _git(repo, "add", "outside.txt")
        (notes / "a.md").write_text("# v2\n", encoding="utf-8")
        (notes / "script.py").write_text("print(1)\n", encoding="utf-8")
        (notes / "ignored.md").write_text("skip\n", encoding="utf-8")
        (notes / "big.md").write_bytes(b"a" * (auto_commit._MAX_FILE_BYTES + 1))

        res = auto_commit.auto_commit_folder(repo, notes)
        self.assertTrue(res.committed, res.reason)
        self.assertEqual(res.files, ("notes/a.md",))
        self.assertEqual(_git(repo, "show", f"{res.commit}:notes/a.md"), "# v2")
        self.assertIn("Gungye Wiki", _git(repo, "log", "-1", "--format=%B", res.commit))
        self.assertIn("notes/a.md", _git(repo, "log", "-1", "--format=%B", res.commit))
        self.assertEqual(_git(repo, "diff", "--cached", "--name-only"), "outside.txt")
        self.assertEqual(_git(repo, "show", f"{res.commit}:outside.txt"), "orig")
        reasons = dict(res.skipped_reasons)
        self.assertIn("unsupported", reasons["notes/script.py"])
        self.assertIn("size limit", reasons["notes/big.md"])

    def test_refuses_active_hooks_in_git_dir_hookspath_and_worktree(self) -> None:
        repo, notes = _init_repo(self.top)
        auto_commit.set_auto_commit(repo, notes, True)
        (notes / "a.md").write_text("# v2\n", encoding="utf-8")
        before = _git(repo, "rev-parse", "HEAD")

        for hook_name in ("pre-commit", "prepare-commit-msg", "commit-msg"):
            hook = repo / ".git" / "hooks" / hook_name
            hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            hook.chmod(0o755)
            res = auto_commit.auto_commit_folder(repo, notes)
            self.assertFalse(res.committed, hook_name)
            self.assertIn(hook_name, res.reason)
            self.assertEqual(_git(repo, "rev-parse", "HEAD"), before)
            hook.unlink()

        husky = repo / ".husky"
        husky.mkdir()
        custom_hook = husky / "pre-commit"
        custom_hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        custom_hook.chmod(0o755)
        _git(repo, "config", "core.hooksPath", ".husky")
        res = auto_commit.auto_commit_folder(repo, notes)
        self.assertFalse(res.committed)
        self.assertIn("pre-commit", res.reason)
        self.assertEqual(_git(repo, "rev-parse", "HEAD"), before)
        _git(repo, "config", "--unset", "core.hooksPath")

        wt = self.top / "linked-wt"
        _git(repo, "worktree", "add", "-q", "-b", "wt-branch", str(wt))
        main_hook = repo / ".git" / "hooks" / "pre-commit"
        main_hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        main_hook.chmod(0o755)
        auto_commit.set_auto_commit(wt, wt / "notes", True)
        (wt / "notes" / "a.md").write_text("# wt edit\n", encoding="utf-8")
        res = auto_commit.auto_commit_folder(wt, wt / "notes")
        self.assertFalse(res.committed)
        self.assertIn("pre-commit", res.reason)
        self.assertEqual(_git(wt, "rev-parse", "HEAD"), before)

    def test_refuses_partially_staged_mm_and_am_files(self) -> None:
        repo, notes = _init_repo(self.top)
        auto_commit.set_auto_commit(repo, notes, True)
        before = _git(repo, "rev-parse", "HEAD")

        (notes / "a.md").write_text("# line1\nline2\n", encoding="utf-8")
        _git(repo, "add", "notes/a.md")
        (notes / "a.md").write_text("# line1\nline2\nwip line3\n", encoding="utf-8")

        (notes / "new.md").write_text("staged new\n", encoding="utf-8")
        _git(repo, "add", "notes/new.md")
        (notes / "new.md").write_text("staged new\nunstaged tail\n", encoding="utf-8")

        res = auto_commit.auto_commit_folder(repo, notes)
        self.assertFalse(res.committed)
        self.assertEqual(_git(repo, "rev-parse", "HEAD"), before)
        reasons = dict(res.skipped_reasons)
        self.assertIn("partially staged", reasons["notes/a.md"])
        self.assertIn("partially staged", reasons["notes/new.md"])
        self.assertIn("line2", _git(repo, "show", ":notes/a.md"))
        self.assertIn("wip line3", (notes / "a.md").read_text(encoding="utf-8"))

    def test_autocrlf_normalizes_crlf_to_lf(self) -> None:
        repo, notes = _init_repo(self.top)
        _git(repo, "config", "core.autocrlf", "true")
        (notes / "a.md").write_bytes(b"one\r\ntwo\r\nthree\r\n")
        _git(repo, "add", "notes/a.md")
        _git(repo, "commit", "-q", "-m", "crlf baseline")
        auto_commit.set_auto_commit(repo, notes, True)

        (notes / "a.md").write_bytes(b"one\r\ntwo\r\nthree\r\nfour\r\n")
        res = auto_commit.auto_commit_folder(repo, notes)
        self.assertTrue(res.committed, res.reason)
        blob = subprocess.run(
            ["git", "show", f"{res.commit}:notes/a.md"], cwd=repo, check=True, capture_output=True
        ).stdout
        self.assertNotIn(b"\r\n", blob)
        self.assertEqual(_git(repo, "diff", "--numstat", f"{res.commit}~1", res.commit, "--", "notes/a.md"), "1\t0\tnotes/a.md")

    def test_skips_files_with_git_filter_attribute(self) -> None:
        repo, notes = _init_repo(self.top)
        (repo / ".gitattributes").write_text("*.md filter=lfs\n", encoding="utf-8")
        _git(repo, "add", ".gitattributes")
        _git(repo, "commit", "-q", "-m", "add lfs filter")
        auto_commit.set_auto_commit(repo, notes, True)
        before = _git(repo, "rev-parse", "HEAD")

        (notes / "a.md").write_text("# modified under lfs\n", encoding="utf-8")
        res = auto_commit.auto_commit_folder(repo, notes)
        self.assertFalse(res.committed)
        self.assertEqual(_git(repo, "rev-parse", "HEAD"), before)
        self.assertIn("filter=lfs", dict(res.skipped_reasons)["notes/a.md"])

    def test_refuses_signed_repo(self) -> None:
        repo, notes = _init_repo(self.top)
        auto_commit.set_auto_commit(repo, notes, True)
        _git(repo, "config", "commit.gpgsign", "true")
        (notes / "a.md").write_text("# v2\n", encoding="utf-8")
        res = auto_commit.auto_commit_folder(repo, notes)
        self.assertFalse(res.committed)
        self.assertIn("signing", res.reason)

    def test_deleted_files_are_not_committed(self) -> None:
        repo, notes = _init_repo(self.top)
        auto_commit.set_auto_commit(repo, notes, True)
        (notes / "a.md").unlink()
        res = auto_commit.auto_commit_folder(repo, notes)
        self.assertFalse(res.committed)
        self.assertEqual(res.deleted, ("notes/a.md",))

    def test_a_hooks_folder_is_read_as_git_reads_it_and_one_that_cannot_be_read_stops(self) -> None:
        repo, notes = _init_repo(Path(self.enterContext(tempfile.TemporaryDirectory())).resolve())
        home = repo.parent
        hook = home / "githooks" / "pre-commit"
        hook.parent.mkdir()
        hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        self.enterContext(mock.patch.dict(os.environ, {"HOME": str(home), "GUNGYE_WIKI_CONFIG_DIR": str(home / "cfg")}))
        auto_commit.set_auto_commit(repo, notes, True)
        (notes / "a.md").write_text("# v2\n", encoding="utf-8")
        head = _git(repo, "rev-parse", "HEAD")
        for named, said in (("~/githooks", "active pre-commit hook"), ("~/not-there", "cannot be read")):
            with self.subTest(named):
                _git(repo, "config", "core.hooksPath", named)
                result = auto_commit.auto_commit_folder(repo, notes)
                self.assertFalse(result.committed)
                self.assertIn(said, result.reason)
                self.assertEqual(_git(repo, "rev-parse", "HEAD"), head)
        _git(repo, "config", "core.hooksPath", os.devnull)
        self.assertTrue(auto_commit.auto_commit_folder(repo, notes).committed, "the user wants no hook")

    def test_refuses_merge_in_progress_and_detached_head(self) -> None:
        repo, notes = _init_repo(self.top)
        auto_commit.set_auto_commit(repo, notes, True)
        head = _git(repo, "rev-parse", "HEAD")
        (notes / "a.md").write_text("# v2\n", encoding="utf-8")

        merge_head = repo / ".git" / "MERGE_HEAD"
        merge_head.write_text(head + "\n", encoding="utf-8")
        res = auto_commit.auto_commit_folder(repo, notes)
        self.assertFalse(res.committed)
        self.assertIn("MERGE_HEAD", res.reason)
        merge_head.unlink()

        _git(repo, "checkout", "--quiet", "--detach", head)
        res = auto_commit.auto_commit_folder(repo, notes)
        self.assertFalse(res.committed)
        self.assertIn("detached", res.reason)

    def test_stops_on_secret_or_key_file(self) -> None:
        repo, notes = _init_repo(self.top)
        auto_commit.set_auto_commit(repo, notes, True)
        before = _git(repo, "rev-parse", "HEAD")
        (notes / ".env").write_text("FOO=bar\n", encoding="utf-8")
        res = auto_commit.auto_commit_folder(repo, notes)
        self.assertFalse(res.committed)
        self.assertIn("refused key/secret file", res.reason)
        self.assertEqual(_git(repo, "rev-parse", "HEAD"), before)
        (notes / ".env").unlink()

        fake_secret = "-----BEGIN OPENSSH " + "PRIVATE KEY-----\nAAAA\n"
        (notes / "leak.md").write_text(fake_secret, encoding="utf-8")
        res = auto_commit.auto_commit_folder(repo, notes)
        self.assertFalse(res.committed)
        self.assertIn("secret", res.reason)
        self.assertEqual(_git(repo, "rev-parse", "HEAD"), before)

    def test_skips_symlink_pointing_outside_folder(self) -> None:
        repo, notes = _init_repo(self.top)
        auto_commit.set_auto_commit(repo, notes, True)
        secret_file = self.top / "outside.md"
        secret_file.write_text("external\n", encoding="utf-8")
        (notes / "link.md").symlink_to(secret_file)
        res = auto_commit.auto_commit_folder(repo, notes)
        self.assertFalse(res.committed)
        self.assertIn("notes/link.md", res.skipped)
        self.assertEqual(dict(res.skipped_reasons)["notes/link.md"], "symlink")

    def test_reports_warning_when_real_index_sync_fails(self) -> None:
        repo, notes = _init_repo(self.top)
        auto_commit.set_auto_commit(repo, notes, True)
        (notes / "a.md").write_text("# v2\n", encoding="utf-8")
        real_git = auto_commit._git

        def fail_real_index(r: Path, args: list[str], *, env: dict[str, str] | None = None, input_bytes: bytes | None = None):
            if args[:1] == ["update-index"] and env is None:
                return mock.MagicMock(returncode=1, stdout=b"", stderr=b"locked")
            return real_git(r, args, env=env, input_bytes=input_bytes)

        with mock.patch.object(auto_commit, "_git", side_effect=fail_real_index):
            res = auto_commit.auto_commit_folder(repo, notes)
        self.assertTrue(res.committed)
        self.assertIn("git reset -- notes/a.md", res.index_warning)

    def test_update_auto_commits_enabled_source_folder(self) -> None:
        doc_repo, notes = _init_repo(self.top, name="doc-repo")
        kb = self.top / "wiki"
        _write_source_kb(kb, notes)
        auto_commit.set_auto_commit(doc_repo, notes, True)
        (notes / "fresh.md").write_text("# Cobalt Policy\n\nCobalt policy details.\n", encoding="utf-8")

        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            update.main(["--kb", str(kb), "--no-map", "--auto-commit"])
        self.assertIn("auto-commit:", out.getvalue(), out.getvalue() + err.getvalue())
        self.assertIn("notes/fresh.md", _git(doc_repo, "show", "--name-only", "--format=", "HEAD"))
        dump_text = "\n".join(p.read_text(encoding="utf-8") for p in (kb / "dumps").rglob("*.sql"))
        self.assertIn("fresh.md", dump_text)

    def test_config_round_trips_and_stops_when_broken(self) -> None:
        weird_repo = '/tmp/repo-"one"\nsecond'
        weird_folder = '/tmp/repo-"one"\nsecond/notes'
        auto_commit._write_entries([(weird_repo, weird_folder)])
        parsed = tomllib.loads((self.cfg / "auto-commit.toml").read_text(encoding="utf-8"))
        self.assertEqual(parsed["folders"], [{"repo": weird_repo, "folder": weird_folder, "enabled": True}])

        cfg_file = self.cfg / "auto-commit.toml"
        broken = "[[folders\nbroken"
        cfg_file.write_text(broken, encoding="utf-8")
        with self.assertRaises(ValueError):
            auto_commit.set_auto_commit(self.top / "r", self.top / "f", True)
        self.assertEqual(cfg_file.read_text(encoding="utf-8"), broken)


if __name__ == "__main__":
    unittest.main()
