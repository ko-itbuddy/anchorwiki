"""One question looks at a repository once before and once after the servers were asked, and never at less than today.

The folders of one repository share a look. Nothing of it is kept for the next question, and a fetch ends it.
"""

from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import tests  # noqa: E402, F401 - settings of its own
from test_fresh_read import GitKBCase, commit_push, git  # noqa: E402

from gungye_wiki.adapters.vcs import git_env, git_facts  # noqa: E402
from gungye_wiki.adapters.vcs.git_env import NotAccepted, repository_at  # noqa: E402
from gungye_wiki.adapters.vcs.worktree_snapshot import GitWorktreeSnapshotter  # noqa: E402
from scripts import answer  # noqa: E402

BAD = ("core.sshCommand", "touch started")


@contextlib.contextmanager
def starts():
    """Every start of git, `run` and `Popen` alike: its arguments after the settings that are always given."""
    seen, real = [], subprocess.Popen.__init__

    def counted(self, args, *rest, **how):
        words = [str(a) for a in args]
        if Path(words[0]).stem == "git":
            at = words.index("--no-pager") + 1
            while words[at] == "-c":
                at += 2
            seen.append(words[at:])
        return real(self, args, *rest, **how)

    with mock.patch.object(subprocess.Popen, "__init__", counted):
        yield seen


class LookTest(GitKBCase):
    def test_the_folders_of_one_repository_share_a_look(self) -> None:
        with starts() as seen, git_facts.command_scope():
            looks = [repository_at(self.user / part) for part in ("code", "docs", "")]
        self.assertEqual(sum(words[0] == "config" for words in seen), 1, seen)
        self.assertTrue(all(look is looks[0] for look in looks))
        self.assertEqual((looks[0].top.resolve(), looks[0].common), (self.user, self.user / ".git"))

    def test_a_repository_inside_another_has_a_look_of_its_own(self) -> None:
        inner = self.user / "code" / "inner"
        git(self.tmp, "init", "-q", "-b", "main", str(inner))
        (inner / "deep").mkdir()
        git(inner, "config", *BAD)
        with git_facts.command_scope():
            self.assertIsNotNone(repository_at(self.user / "code"))
            for folder in (inner, inner / "deep"):
                with self.assertRaises(NotAccepted) as caught:
                    repository_at(folder)
                self.assertEqual(caught.exception.question.folder, inner)

    def test_a_look_that_fails_does_not_stop_the_cleaning_up(self) -> None:
        """The disk may say no for a moment. git is not started then, and the checkouts of this command still go."""
        temporary = self.tmp / "temporary"
        temporary.mkdir()
        with mock.patch.object(tempfile, "tempdir", str(temporary)):
            snapshotter = GitWorktreeSnapshotter(lambda message: None)
            place = str(self.user / "code")
            with git_facts.command_scope():
                snapshotter.prepare(str(self.kb), [(place, "main")])
                self.assertIsNotNone(snapshotter.snapshot("code", place, "main", kb_dir=str(self.kb), require_path=True))
            self.assertTrue(list(temporary.iterdir()))
            with git_facts.command_scope(), mock.patch.object(git_env, "_links_out", side_effect=PermissionError("no")), starts() as seen:
                snapshotter.close()
            self.assertEqual(list(temporary.iterdir()), [])
            self.assertEqual([words for words in seen if words[0] not in ("rev-parse", "config")], [])

    def test_a_worktree_is_not_taken_for_its_main_checkout(self) -> None:
        side = self.tmp / "side"
        git(self.user, "worktree", "add", "-q", "--detach", str(side))
        with git_facts.command_scope():
            main, other = repository_at(self.user), repository_at(side)
        self.assertEqual((main.top.resolve(), other.top.resolve()), (self.user, side))
        self.assertEqual(main.common, other.common)

    def test_what_changes_is_seen_after_a_fetch_and_by_the_next_question(self) -> None:
        for between in (git_facts.forget, None):
            with self.subTest(between), git_facts.command_scope():
                self.assertIsNotNone(repository_at(self.user))
                git(self.user, "config", *BAD)
                if between:
                    between()
                    with self.assertRaises(NotAccepted):
                        repository_at(self.user / "code")
            with git_facts.command_scope(), self.assertRaises(NotAccepted):
                repository_at(self.user)
            git(self.user, "config", "--unset", BAD[0])
        self.assertIsNotNone(repository_at(self.user))  # outside of a command nothing is remembered
        git(self.user, "config", *BAD)
        with self.assertRaises(NotAccepted):
            repository_at(self.user)

    def test_a_refusal_is_no_answer_that_is_kept(self) -> None:
        git(self.user, "config", *BAD)
        with git_facts.command_scope():
            for part in ("code", "docs", "code"):
                with self.assertRaises(NotAccepted):
                    repository_at(self.user / part)

    def test_the_settings_are_what_git_says(self) -> None:
        git(self.user, "config", "branch.Feat/X.remote", "one")
        git(self.user, "config", "--add", "branch.Feat/X.remote", "origin")
        git(self.user, "config", "user.signingkey", "a = b")
        with git_facts.command_scope():
            known = repository_at(self.user).settings
        for key in ("remote.origin.url", "branch.Feat/X.remote", "branch.main.merge", "user.signingkey", "core.bare"):
            self.assertEqual(known[key], git(self.user, "config", "--get", key), key)
        self.assertNotIn("branch.feat/x.remote", known)


class QuestionTest(GitKBCase):
    def ask(self) -> tuple[list[list[str]], str]:
        out, err = io.StringIO(), io.StringIO()
        with starts() as seen, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = answer.main(["rule_0", "--kb", str(self.kb)])
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        self.assertIn("rule_0", out.getvalue())
        return seen, out.getvalue()

    def held_to(self, starts_of_git: int, looks: int) -> None:
        """Numbers, not times. More than that needs a reason, and a new number here. Apple's git is asked once more where its programs lie."""
        for _ in range(2):  # the second question looks as often as the first
            seen, _ = self.ask()
            said = "\n".join(" ".join(words) for words in seen)
            self.assertEqual(sum(words[:2] == ["config", "--list"] for words in seen), looks, said)
            self.assertLessEqual(sum(words != ["--exec-path"] for words in seen), starts_of_git, said)

    def test_a_kb_beside_a_repository_with_a_server(self) -> None:
        """Looked at: the folder of the KB, before and after the server was asked, for outside a repository nothing proves that it is as it was; the repository; the snapshot."""
        commit_push(self.author, {"code/rules.py": "def rule_0():\n    return 0\n"}, "rules")
        self.register()
        self.held_to(33, 4)

    def test_a_kb_in_the_repository_of_its_sources(self) -> None:
        commit_push(self.author, {"code/rules.py": "def rule_0():\n    return 0\n"}, "rules")
        git(self.user, "pull", "-q")
        git(self.user, "remote", "remove", "origin")
        self.kb = self.user / "kb"
        (self.kb / "dumps").mkdir(parents=True)
        self._write_kb_toml(ROOT / "packs" / "code-repo")
        self.register()
        # Three for each source say what of it is not committed; two say which SQL files git holds, as this wiki lacks some.
        self.held_to(21, 1)


if __name__ == "__main__":
    unittest.main()
