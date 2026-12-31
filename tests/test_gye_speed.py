"""Tests for gye fast startup in one Python that behaves like the script alone, conditional git_facts invalidation, and lightweight peer item counts."""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
import venv
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters import parser_packages, peer_folder  # noqa: E402
from gungye_wiki.adapters.peers import read_identity  # noqa: E402
from gungye_wiki.adapters.program import shim_is_safe, shim_target  # noqa: E402
from gungye_wiki.adapters.vcs import git_env, git_facts  # noqa: E402
from gungye_wiki.adapters.vcs.worktree_snapshot import GitWorktreeSnapshotter  # noqa: E402
from gungye_wiki.application.removal_uc import delete_rows  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.peers import ListedKB  # noqa: E402
from scripts import gye, init  # noqa: E402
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


_PROBE = '''"""What a script sees of its start."""
import os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts._python import stop_if_too_old
what = sys.argv[1] if sys.argv[1:] else ""
if what == "packages":
    stop_if_too_old("probe", packages=True)

def main():
    if what == "sees":
        print(sys.argv, __name__, __spec__, __file__, __doc__, sys.modules["__main__"].main is main, os.environ.get("GUNGYE_WIKI_PROBE"))
        print(sys.stdin.isatty(), sys.stdin.read() if not sys.stdin.isatty() else "", sys.stdout.errors, sys.stderr.errors)
    if what == "usage":
        import argparse
        argparse.ArgumentParser().parse_args(["--none"])
    if what == "raises":
        raise ValueError("no such thing")
    if what == "unwritable":
        print("before", flush=True)
        print(chr(0xDC80))
    if what == "started-by":
        print(os.getppid())
    if what == "waits":
        print("ready", flush=True)
        time.sleep(60)
    return {"none": None, "three": 3, "words": "stopped: a reason"}.get(what, 0)

if __name__ == "__main__":
    raise SystemExit(main())
'''


def _program(folder: Path, probe: str) -> Path:
    """A copy of the program in which the command `probe` is ours."""
    for name in ("scripts", "gungye_wiki"):
        shutil.copytree(ROOT / name, folder / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("uv.lock", "pyproject.toml"):
        shutil.copy(ROOT / name, folder / name)
    (folder / "scripts" / f"{probe}.py").write_text(_PROBE, encoding="utf-8")
    return folder


class TestRetiredEntrypoints(unittest.TestCase):
    def test_no_anc_launchers_ship(self) -> None:
        self.assertEqual(list((ROOT / "scripts").glob("anc*")), [])


class SameAsAloneTest(unittest.TestCase):
    """`gye NAME` runs the script in its own process, and nobody can tell it from `python scripts/NAME.py`."""

    def setUp(self) -> None:
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.program = _program(self.tmp / "program", "probe")
        kept = {name: value for name, value in os.environ.items() if not name.startswith(("GUNGYE_WIKI_", "PYTHON"))}
        self.env = {**kept, "HOME": str(self.tmp), "USERPROFILE": str(self.tmp), "GUNGYE_WIKI_CACHE_DIR": str(self.tmp / "cache"), "GUNGYE_WIKI_PROBE": "a setting", "PYTHONUTF8": "1"}

    def ways(self, *flags: str) -> tuple[list[str], list[str]]:
        start = [sys.executable, "-I", "-X", "utf8", *flags]
        return [*start, str(self.program / "scripts" / "gye.py"), "probe"], [*start, str(self.program / "scripts" / "probe.py")]

    def test_exit_code_and_every_byte(self) -> None:
        for what, code in (("sees", 0), ("none", 0), ("three", 3), ("words", 1), ("usage", 2), ("raises", 1), ("unwritable", None), ("packages", 3)):
            with self.subTest(what=what):
                by_gye, alone = (subprocess.run([*way, what], env=self.env, cwd=self.tmp, input=b"yes\n", capture_output=True)
                                 for way in self.ways(*(["-S"] if what == "packages" else [])))
                self.assertEqual((by_gye.returncode, by_gye.stdout, by_gye.stderr), (alone.returncode, alone.stdout, alone.stderr))
                self.assertTrue(alone.stdout or alone.stderr or what in ("none", "three"))
                if code is not None:
                    self.assertEqual(alone.returncode, code)

    @unittest.skipIf(os.name == "nt", "a terminal and a signal of POSIX")
    def test_a_terminal_and_an_interruption_reach_the_script(self) -> None:
        for way in self.ways():
            with self.subTest(way=way[-1]):
                ours, theirs = os.openpty()
                self.addCleanup(os.close, ours)
                done = subprocess.run([*way, "sees"], env=self.env, cwd=self.tmp, stdin=theirs, capture_output=True, text=True, encoding="utf-8")
                os.close(theirs)
                self.assertEqual(done.stdout.splitlines()[1].split()[0], "True", done.stderr)

                with subprocess.Popen([*way, "waits"], env=self.env, cwd=self.tmp, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as waiting:
                    assert waiting.stdout is not None
                    self.assertEqual(waiting.stdout.readline(), b"ready\n")
                    waiting.send_signal(signal.SIGINT)
                    _, said = waiting.communicate()
                self.assertEqual((waiting.returncode, said.count(b"Traceback"), said.splitlines()[-1]), (-signal.SIGINT, 1, b"KeyboardInterrupt"))


class AncDispatchAndShimTest(unittest.TestCase):
    def test_shim_text_includes_direct_python_fast_paths_and_stays_safe(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        clone = tmp / "clone"
        (clone / ".git").mkdir(parents=True)
        (clone / "uv.lock").write_text("lock", encoding="utf-8")
        with mock.patch.object(gye, "ROOT", clone), mock.patch.object(gye.parser_packages, "kind_of", return_value="clone"):
            posix_clone = gye._shim_text(False)
            win_clone = gye._shim_text(True)
        self.assertIn(".venv/bin/python", posix_clone.replace("\\", "/"))  # Windows writes the path in its own way
        self.assertNotIn("UV_PROJECT_ENVIRONMENT=", posix_clone)
        self.assertIn(r".venv\Scripts\python.exe", win_clone)
        shim = tmp / "gye"
        shim.write_text(posix_clone, encoding="utf-8")
        self.assertTrue(shim_is_safe(shim))
        self.assertEqual(shim_target(shim), str(clone))

        copy_root = tmp / "ver" / "0.9.0"
        copy_root.mkdir(parents=True)
        (copy_root / "uv.lock").write_text("lock", encoding="utf-8")
        with mock.patch.object(gye, "ROOT", copy_root), mock.patch.object(gye.parser_packages, "kind_of", return_value="copy"):
            posix_copy = gye._shim_text(False)
            win_copy = gye._shim_text(True)
        self.assertIn("complete", posix_copy)
        self.assertIn("bin/python", posix_copy.replace("\\", "/"))
        self.assertIn("complete", win_copy)
        self.assertIn(r"Scripts\python.exe", win_copy)
        copy_shim = tmp / "gye-copy"
        copy_shim.write_text(posix_copy, encoding="utf-8")
        self.assertTrue(shim_is_safe(copy_shim))
        self.assertEqual(shim_target(copy_shim), str(copy_root))

    @unittest.skipIf(os.name == "nt", "POSIX scripts/gye launcher")
    @unittest.skipIf(os.name == "nt", "the shell form; the Windows one is checked by its lines")
    def test_the_start_script_builds_nothing_for_the_version_and_says_when_it_prepares(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder).resolve()
            (tmp / "bin").mkdir()
            (tmp / "bin" / "uv").write_text(f"#!/bin/sh\necho \"$1\" >> '{tmp}/uv-was-called'\nexit 1\n", encoding="utf-8")
            (tmp / "bin" / "python3").write_text(f"#!/bin/sh\nexec '{sys.executable}' \"$@\"\n", encoding="utf-8")
            for name in ("uv", "python3"):
                (tmp / "bin" / name).chmod(0o755)
            shim = tmp / "gye"
            shim.write_text(gye._shim_text(False), encoding="utf-8")
            env = {"PATH": f"{tmp / 'bin'}:/usr/bin:/bin", "GUNGYE_WIKI_CACHE_DIR": str(tmp / "cache"), "UV_PROJECT_ENVIRONMENT": str(tmp / "env")}
            done = subprocess.run(["sh", str(shim), "--version"], env=env, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual((done.returncode, done.stdout.startswith("Gungye Wiki ")), (0, True), done.stderr)
            self.assertNotIn("preparing", done.stderr)
            called = (tmp / "uv-was-called").read_text() if (tmp / "uv-was-called").exists() else ""
            self.assertNotIn("run", called)
            done = subprocess.run(["sh", str(shim), "check"], env=env, capture_output=True, text=True, encoding="utf-8")
            self.assertIn("preparing its environment", done.stderr)

    @unittest.skipIf(os.name == "nt", "POSIX scripts/gye launcher")
    def test_scripts_gye_starts_the_fetched_python_and_no_second_one(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        program = _program(tmp / "plugin", "map")  # a command that needs the parsers
        packages = tmp / "cache" / f"parsers-{parser_packages.packages_key((program / 'uv.lock').read_bytes())}"
        venv.create(packages, symlinks=True)
        site = next(packages.glob("lib/python*/site-packages"))
        (site / "ours.pth").write_text("\n".join(path for path in sys.path if path.endswith("site-packages")), encoding="utf-8")
        mark = packages / "complete"
        mark.write_text("", encoding="utf-8")  # as an older version left it
        (tmp / "bin").mkdir()
        for name, text in (("uv", f"echo uv >> '{tmp}/uv-was-called'\nexit 1"), ("python3", f"exec '{sys.executable}' \"$@\"")):
            (tmp / "bin" / name).write_text(f"#!/bin/sh\n{text}\n", encoding="utf-8")
            (tmp / "bin" / name).chmod(0o755)
        env = {"PATH": f"{tmp}/bin:/usr/bin:/bin", "HOME": str(tmp / "home"), "GUNGYE_WIKI_CACHE_DIR": str(tmp / "cache")}

        def started_by() -> int:
            done = subprocess.run(["/bin/sh", str(program / "scripts" / "gye"), "map", "started-by"], cwd=tmp, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            return int(done.stdout)

        self.assertNotEqual(started_by(), os.getpid(), "the first start finds the packages, by another Python")
        self.assertEqual(mark.read_bytes(), (program / "uv.lock").read_bytes())
        (tmp / "uv-was-called").unlink()
        self.assertEqual(started_by(), os.getpid(), "the shell became the Python that ran the script")
        self.assertFalse((tmp / "uv-was-called").exists())

    @unittest.skipIf(os.name == "nt", "POSIX scripts/gye launcher")
    def test_scripts_gye_starts_no_python_of_the_open_folder(self) -> None:
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        planted = tmp / "cache" / "parsers-planted"
        (planted / "bin").mkdir(parents=True)
        shutil.copy(ROOT / "uv.lock", planted / "complete")
        (planted / "bin" / "python").write_text(f"#!/bin/sh\necho planted > '{tmp}/ran'\n", encoding="utf-8")
        (planted / "bin" / "python").chmod(0o755)
        for cache, ran in (("cache", False), (str(tmp / "cache"), True)):
            subprocess.run(["/bin/sh", str(ROOT / "scripts" / "gye"), "--version"], cwd=tmp, env={"PATH": "/usr/bin:/bin", "HOME": str(tmp), "GUNGYE_WIKI_CACHE_DIR": cache},
                           stdin=subprocess.DEVNULL, capture_output=True)
            self.assertEqual((tmp / "ran").exists(), ran, cache)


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
