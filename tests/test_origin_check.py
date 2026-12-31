"""The origin check asks every remote in every command, once each and all at the same time."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from hosted import HOST, use_host  # noqa: E402
from gungye_wiki.adapters.vcs.worktree_snapshot import GitWorktreeSnapshotter  # noqa: E402
from gungye_wiki.adapters.vcs import git_env  # noqa: E402
from gungye_wiki.adapters.vcs.git_facts import command_scope  # noqa: E402
from gungye_wiki.application.snapshot_uc import age_of_read  # noqa: E402
from gungye_wiki.domain.model import SourceUnreachableError, UntrustedRepositoryError  # noqa: E402


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


class Counted(GitWorktreeSnapshotter):
    """Notes the git calls that use the network."""

    def __init__(self) -> None:
        self.warned: list[str] = []
        super().__init__(self.warned.append)
        self.network: list[tuple[str, str]] = []
        self.gate: threading.Barrier | None = None

    def _git(self, repo, *args, env=None):
        if args[0] in ("ls-remote", "fetch"):
            self.network.append((args[0], Path(repo).name))
            if self.gate is not None:
                self.gate.wait()  # passes only when all remotes are asked at the same time
        return super()._git(repo, *args, env=env)


class OriginCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.kb = self.root / "kb"
        self.kb.mkdir()
        use_host(self, self.root)
        self.clones = [self.repo(name) for name in ("one", "two")]

    def repo(self, name: str) -> Path:
        work = self.root / f"{name}-work"
        work.mkdir()
        git(work, "init", "-q", "-b", "main")
        self.commit(work, "a.txt", "old", push=False)
        git(work, "branch", "side")
        git(self.root, "clone", "-q", "--bare", str(work), f"{name}.git")
        git(work, "remote", "add", "origin", str(self.root / f"{name}.git"))
        git(self.root, "clone", "-q", f"{HOST}{name}.git", name)
        return self.root / name

    def commit(self, work: Path, file: str, text: str, *, push: bool = True) -> None:
        (work / file).write_text(text, encoding="utf-8")
        git(work, "add", ".")
        git(work, "commit", "-qm", text)
        if push:
            git(work, "push", "-q", "origin", "main")

    def read(self, places, snap: Counted | None = None) -> tuple[Counted, list[str]]:
        snap = snap or Counted()
        self.addCleanup(snap.close)
        snap.prepare(str(self.kb), [(str(p), b) for p, b in places])
        return snap, [
            str(snap.snapshot(f"s{i}", str(p), b, kb_dir=str(self.kb), require_path=True)) for i, (p, b) in enumerate(places)
        ]

    def test_one_question_for_each_repository_and_no_fetch_when_nothing_moved(self) -> None:
        one, two = self.clones
        snap, _ = self.read([(one, None), (one, "main"), (one, "side"), (two, None)])
        self.assertEqual(sorted(snap.network), [("ls-remote", "one"), ("ls-remote", "two")])

    def test_a_moved_branch_is_fetched_and_read(self) -> None:
        self.commit(self.root / "one-work", "a.txt", "new")
        snap, (path, _) = self.read([(self.clones[0], None), (self.clones[1], None)])
        self.assertEqual((Path(path) / "a.txt").read_text(encoding="utf-8"), "new")
        self.assertEqual([n for n in snap.network if n[0] == "fetch"], [("fetch", "one")])

    def test_a_rewritten_branch_is_read_as_the_remote_has_it(self) -> None:
        work = self.root / "one-work"
        self.commit(work, "a.txt", "dropped")
        self.read([(self.clones[0], None)])
        git(work, "reset", "-q", "--hard", "HEAD~1")
        git(work, "push", "-qf", "origin", "main")
        _, (path,) = self.read([(self.clones[0], None)])
        self.assertEqual((Path(path) / "a.txt").read_text(encoding="utf-8"), "old")

    def test_every_command_asks_again(self) -> None:
        for _ in range(2):
            snap, _ = self.read([(self.clones[0], None)])
            self.assertEqual(snap.network, [("ls-remote", "one")])
            snap.close()
        self.read([(self.clones[0], None)], snap)  # the same object after close remembers no tip
        self.assertEqual(len(snap.network), 2)

    def test_the_remotes_are_asked_at_the_same_time(self) -> None:
        snap = Counted()
        snap.gate = threading.Barrier(2)
        self.read([(self.clones[0], None), (self.clones[1], None)], snap)
        self.assertFalse(snap.gate.broken)

    def test_an_unreachable_remote_stops_its_source_and_is_asked_once(self) -> None:
        (self.root / "one.git").rename(self.root / "away.git")
        for branch in (None, "main"):
            snap = Counted()
            with self.assertRaisesRegex(SourceUnreachableError, "(?s)source 's1'.*cannot reach origin.*local content was not used"):
                self.read([(self.clones[1], None), (self.clones[0], branch)], snap)
            self.assertEqual(snap.network.count(("ls-remote", "one")), 1)

    def test_a_branch_the_remote_does_not_have_stops_its_source(self) -> None:
        with self.assertRaisesRegex(SourceUnreachableError, "source 's0'.*'nowhere'"):
            self.read([(self.clones[0], "nowhere")])

    def test_the_kb_is_told_when_it_is_behind_with_one_question(self) -> None:
        kb = self.clones[0]
        self.commit(self.root / "one-work", "b.txt", "later")
        snap = Counted()
        snap.prepare(str(kb), [])
        note = snap.check_kb_repo(str(kb))
        self.assertIn("1 commit(s) behind", str(note))
        self.assertEqual(snap.network, [("ls-remote", "one"), ("fetch", "one")])
        again = Counted()
        self.assertEqual(again.check_kb_repo(str(kb)), note)
        self.assertEqual(again.network, [("ls-remote", "one")])

    def test_settings_nobody_accepted_stop_their_source_and_are_never_passed_over(self) -> None:
        one, two = self.clones
        git(one, "config", "core.sshCommand", "touch started")
        snap = Counted()
        with self.assertRaises(UntrustedRepositoryError):
            self.read([(two, None), (one, None)], snap)
        self.assertNotIn("one", [name for _, name in snap.network])
        self.assertTrue(snap.snapshot("s0", str(two), None, kb_dir=str(self.kb), require_path=True))  # the other one is read
        kb = Counted()
        with self.assertRaises(UntrustedRepositoryError):  # the repository of the KB itself: everything stops
            kb.prepare(str(one), [(str(two), None)])
        self.assertEqual(kb.network, [])

    def test_the_settings_are_examined_once_for_each_folder_also_in_threads(self) -> None:
        with command_scope(), mock.patch.object(git_env, "_examine", side_effect=git_env._examine) as examined:
            self.read([(c, None) for c in self.clones])
        folders = [str(call.args[0]) for call in examined.call_args_list]
        self.assertLess(len(folders), 14, folders)

    def test_a_tip_that_is_not_here_is_fetched(self) -> None:
        """The reference names the new commit already, its objects are missing."""
        work, one = self.root / "one-work", self.clones[0]
        self.commit(work, "a.txt", "new")
        new = git(work, "rev-parse", "HEAD")
        (one / ".git" / "refs" / "remotes" / "origin" / "main").write_text(new + "\n", encoding="utf-8")
        snap, (path,) = self.read([(one, None)])
        self.assertIn(("fetch", "one"), snap.network)
        self.assertEqual((Path(path) / "a.txt").read_text(encoding="utf-8"), "new")

    def test_nothing_is_left_behind(self) -> None:
        snap, paths = self.read([(c, None) for c in self.clones])
        snap.close()
        self.assertFalse([p for p in paths if Path(p).exists()])
        self.assertEqual(len(git(self.clones[0], "worktree", "list").splitlines()), 1)

    # Other commands add and remove worktrees of the same repository. Git itself then stops now and then.

    def failing(self, step: str, times: int, leave: str = "") -> tuple[Counted, list[Path]]:
        """A snapshotter whose `git worktree <step>` or fetch fails so often, as git does, and the folders it was given."""
        snap, asked, whole = Counted(), [], Counted._git

        def _git(repo, *args, env=None):
            if step in args[:2]:
                asked.append(Path(args[-1] if step == "remove" else args[-2]))
                if len(asked) <= times:
                    if leave == "entry":  # it was stopped after it had made its folder below .git
                        entry = Path(repo) / ".git" / "worktrees" / asked[-1].name
                        entry.mkdir(parents=True)
                        (entry / "locked").write_text("initializing", encoding="utf-8")
                    if leave == "files":
                        (asked[-1] / "half.py").write_text("x", encoding="utf-8")
                    return subprocess.CompletedProcess(args, 128, "", "fatal: failed to read .git/commondir")
            return whole(snap, repo, *args, env=env)

        snap._git = _git
        return snap, asked

    def left(self) -> list[str]:
        return [p.name for clone in self.clones for p in (clone / ".git").glob("worktrees/*")]

    def one(self, snap: Counted) -> str:
        return Path(snap.snapshot("one", str(self.clones[0]), "main", kb_dir=str(self.kb), require_path=True)).name

    def test_a_worktree_that_could_not_be_added_is_tried_again(self) -> None:
        snap, asked = self.failing("add", 2, "entry")
        self.assertEqual(self.one(snap), asked[2].name)
        snap.close()
        self.assertEqual((len(set(asked)), [t for t in asked if t.exists()], self.left(), snap.warned), (3, [], [], []))

    def test_it_ends_with_the_reason_when_no_try_helps(self) -> None:
        for leave, tries in (("", 3), ("files", 1)):  # with files in the folder it was not the start that failed
            with self.subTest(leave):
                snap, asked = self.failing("add", 9, leave)
                with self.assertRaisesRegex(SourceUnreachableError, "'one'.*git worktree add failed: fatal: failed to read"):
                    self.one(snap)
                snap.close()
                self.assertEqual((len(asked), [t for t in asked if t.exists()], self.left()), (tries, [], []))

    def test_a_worktree_that_could_not_be_removed_leaves_nothing(self) -> None:
        for times in (1, 9):
            with self.subTest(times):
                snap, asked = self.failing("remove", times)
                self.one(snap)
                self.assertEqual(len(self.left()), 1)
                snap.close()
                self.assertEqual(([t for t in asked if t.exists()], self.left(), snap.warned), ([], [], []))

    def test_a_fetch_that_another_command_was_faster_with(self) -> None:
        snap, asked = self.failing("fetch", 1)
        self.commit(self.root / "one-work", "a.txt", "new")
        tip = git(self.root / "one-work", "rev-parse", "HEAD")
        self.one(snap)
        self.assertEqual((len(asked), snap.commits_read()["one"][0]), (2, tip))
        snap.close()

    def test_a_script_without_the_decorator_leaves_no_worktree(self) -> None:
        """`closes_snapshots` is ours; a script of someone else is cleaned up at the exit of the interpreter."""
        temp = self.root / "temp"
        temp.mkdir()
        script = self.root / "theirs.py"
        script.write_text(
            "import sys\n"
            f"sys.path.insert(0, {str(ROOT)!r})\n"
            "from scripts._wiring import read_at_origin\n"
            "for place in sys.argv[1:]:\n"
            "    print(read_at_origin('s', place, None)[0])\n",
            encoding="utf-8",
        )
        env = {**os.environ, **dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(temp))}
        done = subprocess.run([sys.executable, str(script), *map(str, self.clones)], env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        read = done.stdout.splitlines()
        self.assertEqual([Path(p).parent for p in read], [temp, temp])  # both were read in a worktree of their own
        self.assertEqual(list(temp.glob("kag-snapshot-*")), [])
        for clone in self.clones:
            self.assertEqual(len(git(clone, "worktree", "list").splitlines()), 1)


class AgeTest(unittest.TestCase):
    def test_the_age_of_each_source(self) -> None:
        now = datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc)
        read = [("code", "a" * 40, "2026-01-07T12:00:00+00:00"), ("odd", "b" * 40, "")]
        stamp = {"docs": "2026-01-10T11:58:30+00:00"}
        self.assertEqual(
            age_of_read(read, stamp, ["code", "docs", "odd", "new"], now),
            "code@aaaaaaa committed 3 days ago; odd@bbbbbbb committed at an unknown time; "
            "docs from this machine, last checked 1 minute ago; new from this machine, last checked never",
        )
        self.assertEqual(age_of_read([], None, [], now), "")


if __name__ == "__main__":
    unittest.main()
