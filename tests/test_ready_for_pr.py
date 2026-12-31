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

BUDGET = """import json, sys
from pathlib import Path
size = len(Path('agent-src/instructions.md').read_bytes())
print(json.dumps({'always_total_bytes': size, 'max_always_bytes': 20, 'ok': size <= 20}))
sys.exit(size > 20)
"""

BASE = "release/1.2.0"


class ReadyTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name).resolve() / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", BASE)
        self.git("config", "user.name", "Example Person")
        self.git("config", "user.email", "person@example.org")
        self.git("config", "core.autocrlf", "false")
        self.write(".gitattributes", "* text=auto eol=lf\n")  # holds in a clone too, as in the repository itself
        for name in ("layers", "own_settings", "other"):
            self.write(f"tests/test_{name}.py", "import unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n        pass\n")
        self.write("scripts/project.py", CHECK.format("by-hand"))
        self.write("scripts/security_audit.py", CHECK.format("private"))
        self.write("scripts/skill_share.py", BUDGET)
        self.write("agent-src/instructions.md", "Answer plainly.\n")
        self.write("CHANGELOG.md", "# Changes\n")
        self.write("gungye_wiki/adapters/grouper/old.py", "NAME = 'old'\n")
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
        self.write("gungye_wiki/adapters/grouper/calls.py", "NAME = 'calls'\n")
        self.write("tests/test_calls.py", "import unittest\nfrom gungye_wiki.adapters.grouper.calls import NAME\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.assertEqual(NAME, 'calls')\n")
        self.commit("feat(grouper): group by calls", "-s")

    def said(self, code: int, *args: str) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            got = ready_for_pr.main(["--base", BASE, "--base-commit", BASE, *args])
        self.assertEqual(got, code, out.getvalue())
        return out.getvalue()

    def test_a_good_branch_is_ready_and_nothing_in_the_folder_changes(self) -> None:
        self.good()
        before = self.git("status", "--porcelain", "--ignored"), self.git("for-each-ref"), self.git("config", "--local", "--list")
        out = self.said(0)
        self.assertNotIn("MISSING", out)
        self.assertTrue(out.endswith("\nREADY for a pull request to release/1.2.0\n"), out)
        self.assertIn("3 of 3 test files pass that belong to your change", out)  # test_other names nothing of it
        self.assertNotIn("test_other", out)
        self.assertEqual(before, (self.git("status", "--porcelain", "--ignored"), self.git("for-each-ref"), self.git("config", "--local", "--list")))

    def test_each_thing_that_is_missing_has_its_line_and_its_repair(self) -> None:
        self.write("gungye_wiki/adapters/grouper/calls.py", "NAME = 'calls'\n")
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

    def test_the_size_of_what_is_read_at_each_start(self) -> None:
        self.good()
        self.assertIn("ok      what an AI program reads at each start has 16 bytes, 20 are allowed", self.said(0, "--no-tests"))
        self.write("agent-src/instructions.md", "Answer plainly, please.\n")
        self.commit("docs: a longer rule", "-s")
        out = self.said(1, "--no-tests")
        self.assertIn("MISSING what an AI program reads at each start has 24 bytes, 20 are allowed\n        -> shorten", out)
        self.assertIn("NOT READY: 1 thing(s)", out)
        self.write("scripts/skill_share.py", "raise SystemExit('no such file')\n")
        self.commit("fix: break the measure", "-s")
        self.assertIn("could not be measured: no such file", self.said(1, "--no-tests"))

    def test_files_that_run_on_other_computers_are_named(self) -> None:
        said = "note    this branch changes files that run on other computers: "
        self.good()
        self.write("docs/hooks.md", "How they work.\n")
        self.write(".claude/skills/ask/SKILL.md", "Ask.\n")
        self.commit("docs: tell about hooks", "-s")
        self.assertNotIn(said, self.said(0, "--no-tests"))
        self.write(".github/workflows/ci.yml", "on: push\n")
        self.write("uv.lock", "version = 1\n")
        self.commit("fix: another step", "-s")
        self.assertIn(said + ".github/workflows/ci.yml, uv.lock\n", self.said(0, "--no-tests"))
        self.git("rm", "-q", "uv.lock")
        self.commit("fix: no lock", "-s")
        self.assertIn(said + ".github/workflows/ci.yml\n", self.said(0, "--no-tests"))

    def test_every_file_here_that_starts_by_itself_is_known(self) -> None:
        for name in (".claude/settings.json", ".codex/config.toml", ".codex/hooks.json", ".gemini/settings.json", ".agents/hooks.json", "hooks.json", "hooks/hooks.json",
                     "agent-src/hooks/guard.py", ".claude-plugin/plugin.json", ".antigravity-plugin/plugin.json", "gemini-extension.json", "lsp-servers.toml",
                     ".github/actions/verify/action.yml", "pyproject.toml", "uv.lock", ".python-version", "tests/__init__.py", "tests/ready_for_pr.py", "tests/verify.py"):
            with self.subTest(name):
                self.assertTrue(ready_for_pr.STARTS.fullmatch(name))
                self.assertTrue((ROOT / name).is_file())
        self.assertTrue(ready_for_pr.STARTS.fullmatch(".mcp.json"))

    def test_code_without_a_test(self) -> None:
        self.write("gungye_wiki/adapters/grouper/calls.py", "NAME = 'calls'\n")
        self.commit("feat(grouper): group by calls", "-s")
        self.assertIn("note    the code changed and no test did", self.said(0))

    def test_a_new_file_and_other_arguments_choose_their_tests(self) -> None:
        self.git("switch", "-q", BASE)
        self.write("gungye_wiki/adapters/grouper/old.py", "def name(a):\n    return a\n")
        self.write("tests/test_walks.py", "import unittest\nfrom pathlib import Path\nclass T(unittest.TestCase):\n    def test_it(self):\n"
                   "        self.assertEqual([p.name for p in (Path(__file__).parents[1] / 'gungye_wiki').rglob('*.py')], ['old.py'])\n")
        self.write("tests/test_stands_in.py", "import unittest\nfrom unittest import mock\nfrom gungye_wiki.adapters import grouper\nclass T(unittest.TestCase):\n    def test_it(self):\n"
                   "        with mock.patch.object(grouper, 'name', lambda a: a, create=True):\n            pass\n")
        self.commit("feat: more tests")
        self.git("switch", "-q", "feat/group-by-calls")
        self.git("merge", "-q", BASE)
        self.write("gungye_wiki/adapters/grouper/old.py", "def name(a):\n    return a + 1\n")
        self.commit("feat(grouper): one more", "-s")
        self.assertNotRegex(self.said(0), "test_walks|test_stands_in")
        self.write("gungye_wiki/adapters/grouper/old.py", "def name(a, b):\n    return a + b\n")
        self.commit("feat(grouper): two", "-s")
        out = self.said(0)
        self.assertIn("test_stands_in", out)
        self.assertNotIn("test_walks", out)
        self.good()
        self.assertIn("test_walks fails", self.said(1))

    def test_the_repair_of_the_sign_off_works(self) -> None:
        self.good()
        self.git("commit", "-q", "--amend", "--no-signoff", "-m", "feat(grouper): group by calls")
        repair = re.search(r"-> (git rebase --signoff \w+)", self.said(1, "--no-tests")).group(1)
        self.git(*repair.split()[1:])
        self.said(0, "--no-tests")

    def test_the_base_has_moved(self) -> None:
        self.good()
        self.git("switch", "-q", BASE)
        self.write("README.md", "new\n")
        self.commit("docs: a page")  # not signed: it is no commit of this branch
        self.git("switch", "-q", "feat/group-by-calls")
        self.assertIn("note    release/1.2.0 has moved by 1; nothing collides", self.said(0, "--no-tests"))
        self.git("switch", "-q", BASE)
        self.write("gungye_wiki/adapters/grouper/calls.py", "NAME = 'others'\n")
        self.commit("feat: the same file")
        self.git("switch", "-q", "feat/group-by-calls")
        self.assertRegex(self.said(1, "--no-tests"), r"release/1\.2\.0 has moved by 2 and both changed: .*calls\.py")
        self.git("merge", "-q", "--signoff", "-X", "ours", "-m", "Merge the base", BASE)
        self.assertIn("it stands on the newest release/1.2.0", self.said(0, "--no-tests"))

    def asked(self, code: int, *args: str) -> str:
        """Without a word on the base; the repository on GitHub is the made-up one."""
        out = io.StringIO()
        address = self.repo.parent / "github"
        if not Path(f"{address}.git").exists():
            self.git("clone", "-q", "--bare", str(self.repo), f"{address}.git")
        with mock.patch.object(ready_for_pr, "REPO_URL", str(address)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(ready_for_pr.main(["--no-tests", *args]), code, out.getvalue())
        return out.getvalue()

    def test_the_base_is_the_branch_that_the_work_was_made_from(self) -> None:
        self.git("branch", "release/1.3.0", BASE)
        self.git("remote", "add", "upstream", str(self.repo))
        self.git("fetch", "-q", "upstream")
        self.git("switch", "-q", "--no-track", "-c", "feat/calls-by-name", "upstream/release/1.3.0")
        self.good()
        self.git("config", "branch.feat/calls-by-name.merge", "refs/heads/feat/calls-by-name")  # as after `git push -u origin HEAD`
        self.git("branch", "-m", "feat/name-the-calls")
        out = self.asked(0)
        self.assertTrue(out.startswith("ok      compared with release/1.3.0, from which this branch was made\n"), out)
        self.assertTrue(out.endswith("\nREADY for a pull request to release/1.3.0\n"), out)
        self.assertTrue(self.asked(0, "--base", BASE).startswith("ok      compared with release/1.2.0, as asked for\n"))

    def test_a_base_that_is_not_known_is_asked_for(self) -> None:
        self.git("branch", "main", BASE)
        self.git("branch", "release/old", BASE)
        self.good()  # made from HEAD: git does not know the name
        for made in ((), ("switch", "-q", "-c", "fix/from-the-start", "main"), ("switch", "-q", "--detach")):
            if made:
                self.git(*made)
            out = self.asked(2)
            self.assertIn("Run it again with --base release/X.Y.Z. Open now: release/1.2.0\n", out)
        self.assertIn("--base takes release/X.Y.Z", self.asked(2, "--base", "feat/group-by-calls"))
        self.assertIn("--base takes release/X.Y.Z", self.asked(2, "--base=--upload-pack=x"))

    def test_a_version_that_is_out(self) -> None:
        self.good()
        self.assertIn("release/1.1.0 is not on GitHub; that version may be out already", self.asked(2, "--base", "release/1.1.0"))

    def test_main_and_next_are_the_wrong_base(self) -> None:
        self.good()
        for base in ("main", "next"):
            out = self.said(1, "--no-tests", "--base", base)
            self.assertIn(f"MISSING the pull request goes to {base}; ", out)
            self.assertIn("NOT READY: 1 thing(s) are missing", out)

    def test_the_work_is_on_the_release_branch_itself(self) -> None:
        self.git("switch", "-q", BASE)
        self.assertIn("the work is on release/1.2.0; it needs a branch of its own", self.asked(1))

    def test_names_of_branches(self) -> None:
        self.good()
        for name in ("feature/calls-graph", "feat/calls", "feat/group-v2", "feat/Group-Calls", "feat/a-b-c-d-e", "fix/calls-second", "patch-1"):
            self.git("branch", "-m", name)
            self.assertIn("wanted: feat/", self.said(1, "--no-tests"))
        for name in ("feat/group-by-calls", "docs/say-more", "fix/stale-fetch", "perf/fewer-git-starts"):
            self.git("branch", "-m", name)
            self.assertIn(f"ok      the branch is called {name}", self.said(0, "--no-tests"))
        for name in ("patch-1", "main", "next", BASE, "-x"):  # the pull request is open: nobody can rename its branch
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
        self.write("tests/test_calls.py", "import subprocess, unittest\nfrom gungye_wiki.adapters.grouper.calls import NAME\nclass T(unittest.TestCase):\n    def test_it(self):\n"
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
            self.assertIn("git fetch --unshallow", self.said(2, "--no-tests", "--base-commit", f"origin/{BASE}"))

    def test_no_commit_yet(self) -> None:
        self.assertIn("there is no commit on this branch yet", self.said(1, "--no-tests"))

    def test_without_the_parsers_no_test_fails_for_a_reason_of_ours(self) -> None:
        self.good()
        with mock.patch.object(ready_for_pr, "PARSERS", ("no_such_parser",)):
            self.assertIn("could not look: the tests need the parsers. Run: uv run --extra map --extra ddl ", self.said(2))
            self.said(0, "--no-tests")

    def test_it_says_when_it_could_not_look(self) -> None:
        self.assertIn("could not look", self.said(2, "--base-commit", "nowhere"))
        with mock.patch.object(ready_for_pr, "REPO_URL", str(self.repo.parent / "gone")):
            out = io.StringIO()
            with contextlib.redirect_stderr(out):
                self.assertEqual(ready_for_pr.main(["--no-tests", "--base", BASE]), 2)
            self.assertIn("--base-commit REF", out.getvalue())

    def test_in_ci_the_same_words_stand_on_the_page_of_the_run(self) -> None:
        self.good()
        head = self.git("rev-parse", "HEAD").strip()
        self.git("switch", "-q", "--detach", BASE)
        page = self.repo.parent / "page.md"
        with mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(page)}):
            out = self.said(0, "--no-tests", "--commit", head, "--branch=feat/group-by-calls")
        self.assertIn(out.strip(), page.read_text(encoding="utf-8"))


    def test_a_new_comment_that_tells_history_is_named(self) -> None:
        self.write("gungye_wiki/adapters/grouper/old.py", "NAME = 'old'  # since 0.1.0\nMORE = 1\n")
        self.git("switch", "-q", BASE)
        self.commit("feat: a comment that stands there already", "-s")
        self.git("switch", "-q", "feat/group-by-calls")
        self.git("merge", "-q", BASE)
        self.write("gungye_wiki/adapters/grouper/old.py", "NAME = 'old'  # since 0.1.0\n\nMORE = 1  # see #12\nTEXT = '#13 and 0.2.0'\n")
        self.good()
        out = self.said(0, "--no-tests")
        self.assertIn("note    1 new comment line(s) name an issue or a version: gungye_wiki/adapters/grouper/old.py:3 (#12)\n        -> say what the code does now", out)
        self.write("gungye_wiki/adapters/grouper/old.py", "NAME = 'old'  # since 0.1.0\n\nMORE = 1  # one more\nTEXT = '#13 and 0.2.0'\n")
        self.commit("docs: say what it is", "-s")
        self.assertIn("ok      no new comment names an issue or a version", self.said(0, "--no-tests"))


class RepositoryFallbackTest(unittest.TestCase):
    primary = "https://example.org/owner/new.git"
    previous = "https://example.org/owner/previous"
    fetch = ("fetch", "--quiet", "--no-tags")
    heads = ("ls-remote", "--heads")

    def check_origin(self, origin: str, urls: tuple[str, ...], available: str | None) -> None:
        def git(*args: str, may_fail: bool = False) -> str:
            match args:
                case ("remote", "get-url", "origin"):
                    return origin + "\n"
                case ("fetch", "--quiet", "--no-tags", url, _):
                    if url != available:
                        raise ready_for_pr.CannotLook("repository unavailable")
                    return ""
                case ("ls-remote", "--heads", url, _):
                    return f"abc\trefs/heads/{BASE}\n" if url == available else ""
                case ("rev-parse", "--verify", "FETCH_HEAD^{commit}"):
                    return "abc\n"
                case _:
                    self.fail(f"unexpected git call: {args}, may_fail={may_fail}")

        with mock.patch.object(ready_for_pr, "REPO_URL", self.primary.removesuffix(".git")), mock.patch.object(ready_for_pr, "git", side_effect=git) as called:
            if available is None:
                with self.assertRaisesRegex(ready_for_pr.CannotLook, "repository unavailable"):
                    ready_for_pr.newest(BASE)
            else:
                self.assertEqual(ready_for_pr.newest(BASE), "abc")
            self.assertEqual([call.args[3] for call in called.call_args_list if call.args[:3] == self.fetch], list(urls))
            called.reset_mock()

            self.assertEqual(ready_for_pr.open_releases(), [BASE] if available else [])
            self.assertEqual([call.args[2] for call in called.call_args_list if call.args[:2] == self.heads], list(urls))

    def test_same_owner_origin_is_tried_with_one_git_suffix(self) -> None:
        fallback = f"{self.previous}.git"
        for origin in (self.previous, fallback):
            with self.subTest(origin=origin):
                self.check_origin(origin, (self.primary, fallback), fallback)

    def test_a_different_owner_is_never_tried(self) -> None:
        self.check_origin("https://example.org/owner-other/new.git", (self.primary,), None)

    def test_the_primary_is_only_tried_once_if_it_matches_origin(self) -> None:
        self.check_origin(self.primary, (self.primary,), None)


class HistoryTest(unittest.TestCase):
    def test_what_is_history(self) -> None:
        for text in ("# repaired in #81", "# #81의 오류", "# issue 81", "# 이슈 81", "# see PR 12", "# see GH-45", "# https://example.org/a/issues/7", "# https://example.org/a/pull/7", "# since 0.3.0", "# v1.2.3.", "x = 1  # 0.3.0에서 바꿈"):
            with self.subTest(text=text):
                self.assertEqual([line for line, _ in ready_for_pr.history_in(f"y = 0\n{text}\n")], [2])

    def test_what_is_none(self) -> None:
        for text in ("# only 127.0.0.1 may ask", "# Python 3.11 has it", "# at most 81 rows", "x = '#81 of 0.3.0'", 'x = """\n#81\n"""', "# deprecated: use new(); it goes in 0.6.0",
                     "# deprecated: use new()\n# it goes in 0.6.0", 'def f():\n    """Old name.\n\n    Deprecated: use new(),\n    it goes in 0.6.0.\n    """', "# the colors #a1b2c3 and #112233", "x = ("):
            with self.subTest(text=text):
                self.assertEqual(ready_for_pr.history_in(f"{text}\n"), [])

    def test_docstrings(self) -> None:
        source = '"""Reads.\n\nAdded in 0.3.0.\n"""\nclass A:\n    """See #4."""\n    async def f(self):\n        """One.\n\n        Deprecated: use g().\n\n        Before #5 it was two.\n        """\n'
        self.assertEqual(ready_for_pr.history_in(source), [(3, "0.3.0"), (6, "#4"), (12, "#5")])

    def test_a_deprecated_mark_covers_its_own_paragraph_only(self) -> None:
        marked = 'def a():\n    """Old.\n\n    deprecated: use b, gone in 1.0.0"""'
        for after in ("    # changed for issue 45", "    x = 1  # changed for issue 45"):
            with self.subTest(after=after):
                self.assertEqual(ready_for_pr.history_in(f"{marked}\n{after}\n    return 1\n"), [(5, "issue 45")])
        self.assertEqual(ready_for_pr.history_in(f"{marked}  # changed for issue 45\n"), [(4, "issue 45")])
        self.assertEqual(ready_for_pr.history_in("# deprecated: use b\nx = 1  # since 0.3.0\ny = 2  # since 0.4.0\n"), [(2, "0.3.0"), (3, "0.4.0")])

    def test_lines_that_a_diff_adds(self) -> None:
        diff = "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1,2 @@ def f():\n-x\n+++ b/no.py\n+y\n@@ -9,2 +10,0 @@\n-z\n-z\ndiff --git a/b.py b/b.py\n--- a/b.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n"
        self.assertEqual(ready_for_pr.added_lines(diff), {"a.py": {1, 2}})


class ChosenTestsTest(unittest.TestCase):
    def test_a_grouper_gets_its_tests(self) -> None:
        run, left = ready_for_pr.tests_for(["gungye_wiki/adapters/grouper/mine.py", "scripts/_wiring.py", "tests/test_version.py"], ROOT / "tests")
        self.assertEqual(run[0], "test_version")  # changed itself
        self.assertIn("test_grouper", run)
        self.assertFalse(set(run) & set(left))
        self.assertLessEqual(set(ready_for_pr.ALWAYS), set(run))
        for name in ready_for_pr.ALWAYS:
            self.assertTrue((ROOT / "tests" / f"{name}.py").is_file(), name)


    def test_a_guard_gets_the_test_that_compares_the_two(self) -> None:
        for hook in ("guard", "plugin_guard"):
            with self.subTest(hook=hook):
                run, left = ready_for_pr.tests_for([f"agent-src/hooks/{hook}.py"], ROOT / "tests")
                self.assertIn("test_guards_agree", run + left)

    def test_a_new_file_gets_the_tests_that_walk_over_its_folder(self) -> None:
        walkers = {"test_links", "test_printed_commands", "test_patterns_end", "test_on_path"}  # none of them names a file that is new
        for added, wanted in (("gungye_wiki/application/wholly_new.py", walkers), ("scripts/wholly_new.py", {"test_printed_commands", "test_old_python", "test_only_a_person_says_so"}),
                              ("packs/wholly_new/types.toml", {"test_links", "test_several_packs", "test_relation_catalogue"})):
            with self.subTest(added):
                run, left = ready_for_pr.tests_for([added], ROOT / "tests", added=[added])
                self.assertLessEqual(wanted, set(run))
                self.assertFalse(set(run) & set(left))

    def test_a_function_with_other_arguments_gets_the_tests_with_its_stand_ins(self) -> None:
        name = "gungye_wiki/adapters/pack/no_such_file.py"
        self.assertNotIn("test_first_search_cut", ready_for_pr.tests_for([name], ROOT / "tests")[0])
        self.assertIn("test_first_search_cut", ready_for_pr.tests_for([name], ROOT / "tests", altered={"load"})[0])


class WalksTest(unittest.TestCase):
    HEAD = "import tests\nfrom pathlib import Path\nROOT = Path(__file__).resolve().parents[1]\n"

    def meets(self, source: str, name: str) -> bool:
        return any(ready_for_pr.lists(walk, name) for walk in ready_for_pr.walks(self.HEAD + source))

    def test_the_ways_to_walk(self) -> None:
        for source in ('(ROOT / "gungye_wiki").rglob("*.py")', 'for top in ("gungye_wiki", "scripts"):\n    for p in sorted((ROOT / top).rglob("*.py")):\n        pass',
                       '[p for top in ("gungye_wiki", "scripts") for p in (ROOT / top).rglob("*.py")]', '(ROOT / "gungye_wiki" / "domain").glob("*.py")', '(ROOT / "gungye_wiki/domain").iterdir()',
                       'CODE = ROOT / "gungye_wiki"\nCODE.rglob("*")', '(Path(__file__).parents[1] / "gungye_wiki").rglob("*.py")', '(Path(__file__).parent.parent / "gungye_wiki").glob("**/*.py")',
                       '(ROOT / "gungye_wiki").rglob(PATTERN)', 'import os\nos.walk(ROOT / "gungye_wiki")', 'for folder in (ROOT / "gungye_wiki").iterdir():\n    folder.glob("*.py")'):
            with self.subTest(source):
                self.assertTrue(self.meets(source, "gungye_wiki/domain/new.py"))

    def test_what_walks_elsewhere(self) -> None:
        for source in ('(ROOT / "scripts").rglob("*.py")', '(ROOT / "gungye_wiki").glob("*.py")', '(ROOT / "gungye_wiki").rglob("*.toml")', '(self.tmp / "gungye_wiki").rglob("*.py")',
                       'for folder in ("gungye_wiki", "scripts"):\n    print(folder)\nfolder.rglob("*.py")', '(ROOT / "gungye_wiki" / "domains").iterdir()', 'ROOT = ROOT / "x"\nROOT / "gungye_wiki"'):
            with self.subTest(source):
                self.assertFalse(self.meets(source, "gungye_wiki/domain/new.py"))
        self.assertEqual(ready_for_pr.walks("x = ("), set())


class StandInsTest(unittest.TestCase):
    def test_functions_that_take_other_arguments(self) -> None:
        old = "def same(a): return 1\ndef more(a): pass\ndef gone(): pass\nclass Loader:\n    def __init__(self): pass\n    def load(self, path): pass\n    def text(self): pass\n"
        new = "def same(a): return 2\ndef more(a, *, b=1): pass\ndef new(): pass\nclass Loader:\n    def __init__(self, root): pass\n    def load(self, path, lang='en'): pass\n    def text(self): pass\n"
        self.assertEqual(ready_for_pr.altered(old, new), {"more", "gone", "Loader", "load"})
        self.assertEqual((ready_for_pr.altered("", new), ready_for_pr.altered(old, "x = (")), (set(), set()))

    def test_stand_ins_of_a_test(self) -> None:
        head = "from unittest import mock\nfrom unittest.mock import patch\nimport subprocess, json as j\nfrom pathlib import Path\nfrom gungye_wiki.adapters import pack\nfrom gungye_wiki.adapters.pack import Loader\n"
        for source in ('mock.patch.object(Loader, "load", other)', 'patch.object(Loader, "load")', 'mock.patch("gungye_wiki.adapters.pack.Loader.load")', "mock.patch.multiple(Loader, load=other)",
                       '@mock.patch.object(pack.Loader, "load", autospec=True)\ndef f(): pass', "Loader.load = other", "def f():\n    pack.Loader.load = lambda *a: None"):
            with self.subTest(source):
                self.assertEqual(ready_for_pr.stand_ins(head + source), {"load"})
        for source in ('mock.patch.object(subprocess, "load")', 'mock.patch.object(j, "load")', 'mock.patch.object(Path, "load")', 'mock.patch("json.load")', "self.load = other", 'mock.patch.dict(x, load=1)',
                       'mock.patch.object(Loader, name)', 'Loader.load()', "x = ("):
            with self.subTest(source):
                self.assertEqual(ready_for_pr.stand_ins(head + source), set())


class PagesTest(unittest.TestCase):
    PAGES = ("CONTRIBUTING.md", "docs/i18n/CONTRIBUTING.en.md", "docs/contributing/first-contribution.md", "docs/contributing/first-contribution.en.md",
             "docs/contributing/areas.md", "docs/tips-for-contributors.md", "docs/i18n/tips-for-contributors.en.md", "agent-src/contributor/contribute/skill.src.md")

    def test_every_link_and_every_file_is_there(self) -> None:
        for page in self.PAGES:
            text = (ROOT / page).read_text(encoding="utf-8")
            for target in re.findall(r"\]\((?!https?:|#)([^)#]+)", text):
                self.assertTrue(((ROOT / page).parent / target).exists(), f"{page}: {target}")
            for name in re.findall(r"`((?:gungye_wiki|scripts|tests|docs|packs|agent-src)/[\w./-]+)`", text):
                self.assertTrue((ROOT / name).exists(), f"{page}: {name}")

    def test_first_contribution_installs_skills_before_opening_the_ai(self) -> None:
        for page in ("first-contribution.md", "first-contribution.en.md"):
            with self.subTest(page=page):
                text = (ROOT / "docs/contributing" / page).read_text(encoding="utf-8")
                step = text.split("## 3.", 1)[1].split("## 4.", 1)[0]
                commands = re.findall(r"^uv run scripts/project\.py$", step, re.M)
                self.assertEqual(commands, ["uv run scripts/project.py"])
                self.assertLess(step.index("git switch"), step.index(commands[0]))
                self.assertLess(step.index(commands[0]), step.index("`contribute`"))

    def test_both_languages_name_the_same_commands_and_steps(self) -> None:
        commands = lambda text: [re.sub(r"<[^>]*>", "<>", line.strip()) for block in re.findall(r"```bash\n(.*?)```", text, re.S) for line in block.splitlines()]
        for pages in (("docs/contributing/first-contribution.md", "docs/contributing/first-contribution.en.md"), ("docs/tips-for-contributors.md", "docs/i18n/tips-for-contributors.en.md")):
            with self.subTest(pages[0]):
                korean, english = ((ROOT / page).read_text(encoding="utf-8") for page in pages)
                self.assertEqual(commands(korean), commands(english))
                self.assertEqual(re.findall(r"(?m)^##+ ", korean), re.findall(r"(?m)^##+ ", english))
                self.assertGreater(len(commands(korean)), 10)


if __name__ == "__main__":
    unittest.main()
