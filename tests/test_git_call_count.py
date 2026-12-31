"""git is asked a fixed number of times in a command, however many files and evidence rows there are."""

from __future__ import annotations

import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: E402, F401 - settings of its own
from test_fresh_read import GitKBCase, commit_push, git

from gungye_wiki.adapters.vcs import git_env, git_facts
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl
from gungye_wiki.adapters.vcs.questions import open_questions
from gungye_wiki.adapters.vcs.worktree_snapshot import GitWorktreeSnapshotter
from gungye_wiki.domain.model import Source
from scripts import answer, ingest


class GitCallCountTest(GitKBCase):
    def _count(self, command, *args: str) -> int:
        calls = []
        real_run = subprocess.run

        def counting_run(argv, *rest, **kwargs):
            if Path(argv[0]).stem == "git":  # on Windows the full path of git.exe
                calls.append(argv)
            return real_run(argv, *rest, **kwargs)

        out, err = io.StringIO(), io.StringIO()
        with mock.patch("subprocess.run", counting_run), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = command([*args, "--kb", str(self.kb)])
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        return len(calls)

    def _measure(self, files: int, functions: int) -> tuple[int, int]:
        """(answer, ingest) git calls for a fresh KB of `files` x `functions`."""
        self.setUp()
        commit_push(
            self.author,
            {
                f"code/module_{f}.py": "".join(f"def rule_{f}_{n}():\n    return {n}\n\n\n" for n in range(functions))
                for f in range(files)
            },
            "modules",
        )
        self.register()
        return self._count(answer.main, "rule_0_1"), self._count(ingest.main)

    def test_calls_grow_neither_with_files_nor_with_evidence_rows(self) -> None:
        few_rows = self._measure(files=2, functions=2)
        many_rows = self._measure(files=2, functions=20)
        many_files = self._measure(files=6, functions=2)

        self.assertGreater(min(few_rows), 0, "no call was counted")
        self.assertEqual(few_rows, many_rows)
        self.assertEqual(few_rows, many_files)


class AskedOnceTest(GitKBCase):
    """What git has answered in a command is not asked again when nothing in between can change the answer."""

    def _asked(self, step) -> list[list[str]]:
        calls: list[list[str]] = []
        real_run = subprocess.run

        def noting_run(argv, *rest, **kwargs):
            if Path(argv[0]).stem == "git":
                calls.append(list(argv))
            return real_run(argv, *rest, **kwargs)

        with git_facts.command_scope(), mock.patch("subprocess.run", noting_run):
            step()
        return calls

    def test_a_folder_in_no_checkout_is_asked_about_once(self) -> None:
        reader = GitWorktreeSnapshotter(self.fail)
        calls = self._asked(lambda: self.assertIsNone(reader.check_kb_repo(str(self.kb))))
        self.assertEqual(len([c for c in calls if "--show-toplevel" in c]), 1, calls)

    def test_a_tip_that_is_already_here_is_looked_up_once(self) -> None:
        reader = GitWorktreeSnapshotter(self.fail)
        self.addCleanup(reader.close)
        calls = self._asked(
            lambda: reader.snapshot("app", str(self.user / "code"), "main", kb_dir=str(self.kb), require_path=True)
        )
        self.assertEqual([c for c in calls if "fetch" in c], [])
        self.assertEqual(len([c for c in calls if "refs/remotes/origin/main^{commit}" in c]), 1, calls)


class LookedAtAgainTest(unittest.TestCase):
    """After `forget` git is started for the settings of a folder only when a file they rest on holds something else."""

    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repo, self.own = self.top / "repo", self.top / "gitconfig"
        (self.repo / "docs").mkdir(parents=True)
        self.own.write_text("[user]\n\tname = T\n", encoding="utf-8")
        self.enterContext(mock.patch.dict("os.environ", GIT_CONFIG_GLOBAL=str(self.own)))
        git(self.repo, "init", "-q", "-b", "main")
        self.enterContext(git_facts.command_scope())
        for _ in range(2):  # the first look finds out which settings files there are
            self.starts()

    def starts(self) -> int:
        git_facts.forget()
        with mock.patch.object(git_env, "_ask", side_effect=git_env._ask) as asked:
            git_env.repository_at(self.repo / "docs")
        return asked.call_count

    def test_nothing_changed(self) -> None:
        self.assertEqual(self.starts(), 0)

    def test_a_setting_that_starts_a_program_is_seen_at_the_next_look(self) -> None:
        git(self.repo, "config", "core.sshCommand", "touch started")
        with self.assertRaises(git_env.NotAccepted):
            self.starts()

    def test_whatever_decides_the_answer_brings_a_new_look(self) -> None:
        def write(file: Path, text: str) -> None:
            file.write_text(text, encoding="utf-8")

        changes = {
            "a setting of the user": lambda: write(self.own, "[user]\n\tname = Other\n"),
            "a branch": lambda: write(self.repo / ".git" / "HEAD", "ref: refs/heads/side\n"),
            "settings of this checkout alone": lambda: write(self.repo / ".git" / "config.worktree", ""),
            "a repository in the folder": lambda: git(self.repo / "docs", "init", "-q"),
        }
        for what, change in changes.items():
            with self.subTest(what):
                change()
                self.assertGreater(self.starts(), 0)
                self.assertEqual(self.starts(), 0)
        self.assertEqual(git_env.repository_at(self.repo / "docs").top, self.repo / "docs")

    def test_a_file_that_the_user_includes_counts_before_it_is_there(self) -> None:
        self.own.write_text("[include]\n\tpath = more\n", encoding="utf-8")
        self.starts(), self.starts()
        self.assertEqual(self.starts(), 0)
        (self.top / "more").write_text("[protocol]\n\tallow = never\n", encoding="utf-8")
        self.assertGreater(self.starts(), 0)
        self.assertTrue(git_env.repository_at(self.repo / "docs").own_protocols)


class SideBySideTest(GitKBCase):
    def test_folders_of_one_repository_share_a_look_also_when_repositories_are_looked_at_side_by_side(self) -> None:
        folders = [self.user / name for name in ("code", "docs", "code/deeper")]
        for folder in folders:
            folder.mkdir(parents=True, exist_ok=True)
        for _ in range(5):
            with git_facts.command_scope(), mock.patch.object(git_env, "_look", side_effect=git_env._look) as looked:
                self.assertEqual(open_questions(self.kb, [*folders, self.author]), [])
            tops = [call.args[1].stdout.partition("\n")[0] for call in looked.call_args_list if call.args[1].returncode == 0]
            self.assertEqual(sorted(map(Path, tops)), sorted([self.user, self.author]))


class PerSourceTest(GitKBCase):
    def test_a_source_is_asked_about_in_few_starts(self) -> None:
        """A bound for one more source with a remote and one more without, in a command that finds nothing changed."""
        def command() -> int:
            calls, real_run = [], subprocess.run

            def counting_run(argv, *rest, **kwargs):
                calls.append(argv)
                return real_run(argv, *rest, **kwargs)

            snap = GitWorktreeSnapshotter(self.fail)
            with git_facts.command_scope(), mock.patch("subprocess.run", counting_run):
                snap.prepare(str(self.kb), [(str(place), None) for place in places])
                for number, place in enumerate(places):
                    snap.snapshot(f"s{number}", str(place), None, kb_dir=str(self.kb), require_path=True)
                snap.close()
            return len(calls)

        places = [self.user / "code"]
        one = command()
        alone = self.user.parent / "alone"
        alone.mkdir()
        (alone / "a.md").write_text("x\n", encoding="utf-8")
        for args in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-qm", "one"]):
            git(alone, *args)
        places.append(alone)
        self.assertLessEqual(command() - one, 5, "where it lies, its settings, its commit, its state, its kinds of files")
        self.assertLessEqual(one, 15)


class ListedNamesTest(GitKBCase):
    def test_the_files_of_a_commit_are_listed_once_in_a_command(self) -> None:
        vcs, src = GitVersionControl(), Source(name="own", kind="code", location=str(self.author), main_branch="main")
        listed, real_run = [], subprocess.run

        def counting_run(argv, *rest, **kwargs):
            if "ls-tree" in argv and "--name-only" in argv:
                listed.append(argv)
            return real_run(argv, *rest, **kwargs)

        with mock.patch("subprocess.run", counting_run), git_facts.command_scope():
            first = vcs.list_files(src)
            first.append("changed by the one who asked")
            again = vcs.list_files(src)
            self.assertEqual(len(listed), 1)
            self.assertEqual(again, first[:-1])
            self.assertEqual([*vcs.entries(src, "main")], again)
            git_facts.forget()
            self.assertEqual(vcs.list_files(src), again)
            self.assertEqual(len(listed), 2)


class PrefetchTest(unittest.TestCase):
    def test_what_is_read_together_is_what_git_says_for_each_file(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        files = {"in/a.py": b"x = 1\r\ny = 2\r\n", "in/b.txt": b"\xff\xfe bad\n", "in/\uac00 b.py": "\ud55c = 1\n".encode(), "in/empty.py": b""}
        for name, content in files.items():
            (root / name).parent.mkdir(exist_ok=True)
            (root / name).write_bytes(content)
        for args in (["init", "-q", "-b", "main"], ["config", "core.autocrlf", "false"], ["add", "."],
                     ["-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qm", "one"]):
            subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
        vcs, src = GitVersionControl(), Source("s", "code", str(root / "in"), "main")
        names = [n[3:] for n in files]

        def shown(name: str) -> str:
            try:
                return vcs.show(src, sha, name)
            except UnicodeDecodeError:
                return "not UTF-8"

        def facts() -> list[tuple[str, str, bool]]:
            return [(shown(n), vcs.blob_sha(src, sha, n), vcs.exists(src, sha, n)) for n in names]

        sha = vcs.head(src)
        alone = facts()
        self.assertEqual(shown("b.txt"), "not UTF-8")
        with git_facts.command_scope():
            vcs.prefetch(src, sha, [*names, "gone.py"])
            with mock.patch.object(vcs, "_spawn", side_effect=AssertionError("git was started")):
                self.assertEqual(facts(), alone)
            self.assertFalse(vcs.exists(src, sha, "gone.py"))
            vcs.prefetch(src, "0" * 40, names)  # an unknown commit is only a missed hint

    def test_missing_files_are_told_from_folders_and_submodules_by_one_list(self) -> None:
        for below in ("", "code"):
            with self.subTest(below), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp).resolve() / "repo"
                base = repo / below
                (base / "sub").mkdir(parents=True)
                for name in ("a.py", "sub/b.py", "\u00e9.py"):
                    (base / name).write_text("x = 1\n", encoding="utf-8")
                git(repo, "init", "-q", "-b", "main")
                git(repo, "add", "-A")
                git(repo, "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},{f'{below}/' if below else ''}module")
                git(repo, "commit", "-qm", "one")
                vcs, src = GitVersionControl(), Source("app", "code", str(base), "main", "{}")
                sha, gone = vcs.head(src), [f"gone{n}.py" for n in range(5)]
                others = ["sub", "module", "sub/", "sub//b.py", "module/x.py", "A.py", "a.py/x", "e\u0301.py", "\u00e9.py", "a.py"]

                def said(names: list[str]) -> dict[str, object]:
                    found = {}
                    for name in names:
                        try:
                            found[name] = vcs.exists(src, sha, name)
                        except (RuntimeError, ValueError) as exc:
                            found[name] = str(exc)
                    return found

                alone = said([*gone, *others])
                self.assertEqual([alone[n] for n in ("gone0.py", "sub", "module", "a.py")], [False, True, True, True])
                with git_facts.command_scope(), mock.patch.object(vcs, "_spawn", wraps=vcs._spawn) as started:
                    vcs.head(src)
                    vcs.prefetch(src, sha, [*gone, *others])
                    before = started.call_count
                    self.assertEqual(said(gone), dict.fromkeys(gone, False))
                    self.assertEqual(started.call_count, before, "one list answers for all of them")
                    self.assertEqual(said([*gone, *others]), alone)


if __name__ == "__main__":
    unittest.main()
