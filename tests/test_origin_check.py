"""The origin check asks every remote in every command, once each and all at the same time."""

from __future__ import annotations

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

from hosted import HOST, use_host  # noqa: E402
from kagkit.adapters.vcs.worktree_snapshot import GitWorktreeSnapshotter  # noqa: E402
from kagkit.adapters.vcs import git_env  # noqa: E402
from kagkit.adapters.vcs.git_facts import command_scope  # noqa: E402
from kagkit.application.snapshot_uc import age_of_read  # noqa: E402
from kagkit.domain.model import SourceUnreachableError, UntrustedRepositoryError  # noqa: E402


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
                self.gate.wait(timeout=20)  # passes only when all remotes are asked at the same time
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
