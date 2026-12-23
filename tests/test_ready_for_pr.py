"""What a contributor hears before a pull request, on a made-up repository, and that the pages say what is there."""

from __future__ import annotations

import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import ready_for_pr  # noqa: E402

CHECK = "import sys\nfrom pathlib import Path\nif Path({!r}).exists():\n    sys.exit('this is wrong here')\n"


class ReadyTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name).resolve() / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "next")
        self.git("config", "user.name", "Example Person")
        self.git("config", "user.email", "person@example.org")
        self.git("config", "core.autocrlf", "false")
        for name in ("layers", "own_settings", "other"):
            self.write(f"tests/test_{name}.py", "import unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n        pass\n")
        self.write("scripts/project.py", CHECK.format("by-hand"))
        self.write("scripts/security_audit.py", CHECK.format("private"))
        self.write("CHANGELOG.md", "# Changes\n")
        self.write("kagkit/adapters/grouper/old.py", "NAME = 'old'\n")
        self.commit("feat: the beginning")
        self.git("switch", "-q", "-c", "feat/group-by-calls")
        self.enterContext(mock.patch.object(ready_for_pr, "ROOT", self.repo))
        self.enterContext(mock.patch.object(ready_for_pr, "PARSERS", ()))
        self.enterContext(mock.patch.dict(os.environ))
        for name in ("GITHUB_STEP_SUMMARY", ready_for_pr.verify.RUNS):
            os.environ.pop(name, None)

    def git(self, *args: str) -> str:
        assert self.repo != ROOT
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, encoding="utf-8").stdout

    def write(self, name: str, text: str) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def commit(self, message: str, *more: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message, *more)

    def good(self) -> None:
        self.write("kagkit/adapters/grouper/calls.py", "NAME = 'calls'\n")
        self.write("tests/test_calls.py", "import unittest\nfrom kagkit.adapters.grouper.calls import NAME\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.assertEqual(NAME, 'calls')\n")
        self.commit("feat(grouper): group by calls", "-s")

    def said(self, code: int, *args: str) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            got = ready_for_pr.main(["--next", "next", *args])
        self.assertEqual(got, code, out.getvalue())
        return out.getvalue()

    def test_a_good_branch_is_ready_and_nothing_in_the_folder_changes(self) -> None:
        self.good()
        before = self.git("status", "--porcelain", "--ignored"), self.git("for-each-ref"), self.git("config", "--local", "--list")
        out = self.said(0)
        self.assertNotIn("MISSING", out)
        self.assertTrue(out.endswith("\nREADY for a pull request to next\n"), out)
        self.assertIn("3 of 3 test files pass that belong to your change", out)  # test_other names nothing of it
        self.assertNotIn("test_other", out)
        self.assertEqual(before, (self.git("status", "--porcelain", "--ignored"), self.git("for-each-ref"), self.git("config", "--local", "--list")))

    def test_each_thing_that_is_missing_has_its_line_and_its_repair(self) -> None:
        self.write("kagkit/adapters/grouper/calls.py", "NAME = 'calls'\n")
        self.write("CHANGELOG.md", "# Changes\n- mine\n")
        self.write("by-hand", "")
        self.write("private", "")
        self.commit("feat(grouper): group by calls")
        self.write("tests/test_layers.py", "import unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.fail('no such layer')\n")
        self.commit("fix: break a test", "-s")
        self.write("forgotten.txt", "x")
        self.git("branch", "-m", "my-work")
        out = self.said(1)
        for wanted in ("the branch is called my-work", "git branch -m feat/", "no Signed-off-by in ", "git rebase --signoff ", "1 file(s) are not committed: forgotten.txt",
                       "CHANGELOG.md is changed: write the sentence into the text of the pull request", "this is wrong here", "change agent-src/", "take it out of every commit",
                       "MISSING a token, a key or a file of secrets is in this branch: this is wrong here", "MISSING files for the AI programs differ",
                       "test_layers fails: FAIL: test_it", "-p test_layers.py", "NOT READY: 7 thing(s) are missing"):
            self.assertIn(wanted, out)
        self.assertNotIn("was found", out)
        for line, after in zip(out.splitlines(), out.splitlines()[1:]):
            if line.startswith("MISSING"):
                self.assertTrue(after.startswith("        -> "), line)

    def test_code_without_a_test(self) -> None:
        self.write("kagkit/adapters/grouper/calls.py", "NAME = 'calls'\n")
        self.commit("feat(grouper): group by calls", "-s")
        self.assertIn("note    the code changed and no test did", self.said(0))

    def test_the_repair_of_the_sign_off_works(self) -> None:
        self.good()
        self.git("commit", "-q", "--amend", "--no-signoff", "-m", "feat(grouper): group by calls")
        repair = re.search(r"-> (git rebase --signoff \w+)", self.said(1, "--no-tests")).group(1)
        self.git(*repair.split()[1:])
        self.said(0, "--no-tests")

    def test_next_has_moved(self) -> None:
        self.good()
        self.git("switch", "-q", "next")
        self.write("README.md", "new\n")
        self.commit("docs: a page")  # not signed: it is no commit of this branch
        self.git("switch", "-q", "feat/group-by-calls")
        self.assertIn("note    next has moved by 1; nothing collides", self.said(0, "--no-tests"))
        self.git("switch", "-q", "next")
        self.write("kagkit/adapters/grouper/calls.py", "NAME = 'others'\n")
        self.commit("feat: the same file")
        self.git("switch", "-q", "feat/group-by-calls")
        self.assertRegex(self.said(1, "--no-tests"), r"next has moved by 2 and both changed: .*calls\.py")
        self.git("merge", "-q", "--signoff", "-X", "ours", "-m", "Merge next", "next")
        self.assertIn("it stands on the newest next", self.said(0, "--no-tests"))

    def test_names_of_branches(self) -> None:
        self.good()
        for name in ("feature/calls-graph", "feat/calls", "feat/group-v2", "feat/Group-Calls", "feat/a-b-c-d-e", "fix/calls-second", "patch-1"):
            self.git("branch", "-m", name)
            self.assertIn("wanted: feat/", self.said(1, "--no-tests"))
        for name in ("feat/group-by-calls", "docs/say-more", "fix/stale-fetch", "perf/fewer-git-starts"):
            self.git("branch", "-m", name)
            self.assertIn(f"ok      the branch is called {name}", self.said(0, "--no-tests"))
        for name in ("patch-1", "main", "next", "-x"):  # the pull request is open: nobody can rename its branch
            self.assertIn(f"note    the branch is called {name}, which does not follow the rule", self.said(0, "--no-tests", f"--branch={name}"))
        self.git("switch", "-q", "--detach")
        self.assertIn("the work is on no branch; it needs a branch of its own", self.said(1, "--no-tests"))

    def test_what_lies_on_other_branches_is_not_looked_at(self) -> None:
        self.write("scripts/security_audit.py", "import subprocess, sys\nsys.exit('found' if 'TOKEN' in subprocess.run(['git', 'log', '--all', '-p', '--format=%h', '--', 'notes.txt'], capture_output=True, text=True).stdout else 0)\n")
        self.good()
        self.git("tag", "-a", "-m", "old", "old")
        self.git("switch", "-q", "-c", "feat/another-thing")
        self.write("notes.txt", "TOKEN\n")
        self.commit("feat: another thing", "-s")
        self.said(1, "--no-tests")
        self.git("tag", "-a", "-m", "mine", "mine")
        self.git("switch", "-q", "feat/group-by-calls")
        self.assertIn("Names of companies and customers and internal addresses only you can see", self.said(0, "--no-tests"))

    def test_the_tests_do_not_see_the_git_settings_of_the_user(self) -> None:
        self.good()
        self.write("tests/test_calls.py", "import subprocess, unittest\nfrom kagkit.adapters.grouper.calls import NAME\nclass T(unittest.TestCase):\n    def test_it(self):\n"
                   "        self.assertEqual(subprocess.run(['git', 'config', '--global', 'commit.gpgsign'], capture_output=True, text=True).stdout, '')\n")
        self.commit("test: the settings", "-s")
        settings = self.repo.parent / "settings-of-the-user"
        settings.write_text("[commit]\n\tgpgsign = true\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(settings)}):
            self.said(0)

    def test_a_clone_with_a_part_of_the_history(self) -> None:
        self.good()
        part = self.repo.parent / "part"
        self.git("clone", "-q", "--depth", "1", "--no-single-branch", self.repo.as_uri(), str(part))
        with mock.patch.object(ready_for_pr, "ROOT", part):
            self.assertIn("git fetch --unshallow", self.said(2, "--no-tests", "--next", "origin/next"))

    def test_no_commit_yet(self) -> None:
        self.assertIn("there is no commit on this branch yet", self.said(1, "--no-tests"))

    def test_without_the_parsers_no_test_fails_for_a_reason_of_ours(self) -> None:
        self.good()
        with mock.patch.object(ready_for_pr, "PARSERS", ("no_such_parser",)):
            self.assertIn("could not look: the tests need the parsers. Run: uv run --extra map --extra ddl ", self.said(2))
            self.said(0, "--no-tests")

    def test_it_says_when_it_could_not_look(self) -> None:
        self.assertIn("could not look", self.said(2, "--next", "nowhere"))
        with mock.patch.object(ready_for_pr, "REPO_URL", str(self.repo.parent / "gone")):
            out = io.StringIO()
            with contextlib.redirect_stderr(out):
                self.assertEqual(ready_for_pr.main(["--no-tests"]), 2)
            self.assertIn("--next REF", out.getvalue())

    def test_in_ci_the_same_words_stand_on_the_page_of_the_run(self) -> None:
        self.good()
        head = self.git("rev-parse", "HEAD").strip()
        self.git("switch", "-q", "--detach", "next")
        page = self.repo.parent / "page.md"
        with mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(page)}):
            out = self.said(0, "--no-tests", "--commit", head, "--branch=feat/group-by-calls")
        self.assertIn(out.strip(), page.read_text(encoding="utf-8"))


class ChosenTestsTest(unittest.TestCase):
    def test_a_grouper_gets_its_tests(self) -> None:
        run, left = ready_for_pr.tests_for(["kagkit/adapters/grouper/mine.py", "scripts/_wiring.py", "tests/test_version.py"], ROOT / "tests")
        self.assertEqual(run[0], "test_version")  # changed itself
        self.assertIn("test_grouper", run)
        self.assertFalse(set(run) & set(left))
        self.assertLessEqual(set(ready_for_pr.ALWAYS), set(run))
        for name in ready_for_pr.ALWAYS:
            self.assertTrue((ROOT / "tests" / f"{name}.py").is_file(), name)


class PagesTest(unittest.TestCase):
    PAGES = ("CONTRIBUTING.md", "docs/i18n/CONTRIBUTING.en.md", "docs/contributing/first-contribution.md", "docs/contributing/first-contribution.en.md",
             "docs/contributing/areas.md", "agent-src/contributor/contribute/SKILL.md")

    def test_every_link_and_every_file_is_there(self) -> None:
        for page in self.PAGES:
            text = (ROOT / page).read_text(encoding="utf-8")
            for target in re.findall(r"\]\((?!https?:|#)([^)#]+)", text):
                self.assertTrue(((ROOT / page).parent / target).exists(), f"{page}: {target}")
            for name in re.findall(r"`((?:kagkit|scripts|tests|docs|packs|agent-src)/[\w./-]+)`", text):
                self.assertTrue((ROOT / name).exists(), f"{page}: {name}")

    def test_both_languages_name_the_same_commands_and_steps(self) -> None:
        korean, english = ((ROOT / f"docs/contributing/first-contribution{end}.md").read_text(encoding="utf-8") for end in ("", ".en"))
        commands = lambda text: [re.sub(r"<[^>]*>", "<>", line.strip()) for block in re.findall(r"```bash\n(.*?)```", text, re.S) for line in block.splitlines()]
        self.assertEqual(commands(korean), commands(english))
        self.assertEqual(len(re.findall(r"(?m)^## ", korean)), len(re.findall(r"(?m)^## ", english)))
        self.assertGreater(len(commands(korean)), 10)


if __name__ == "__main__":
    unittest.main()
