"""A clone made by tag has no local branch: the knowledge base's own repository is then read at the branch fetched from origin."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.domain.model import Source  # noqa: E402
from scripts import add_source, fetch, init  # noqa: E402
from test_map_kb import run  # noqa: E402
from test_map_write import commit, git  # noqa: E402


class TestCloneByTag(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.origin = self.top / "origin"
        self.origin.mkdir()
        git(self.origin, "init", "-b", "main")
        self.ok(init.main, "--kb", str(self.origin / "kb"), "--pack", str(ROOT / "packs" / "code-repo"))
        (self.origin / "code").mkdir()
        (self.origin / "code" / "a.py").write_text("def a():\n    return 1\n", encoding="utf-8")
        self.ok(add_source.main, "app", "../code", "--kb", str(self.origin / "kb"), "--kind", "code", "--branch", "main")
        commit(self.origin, {"code/b.py": "B = 1\n"})
        git(self.origin, "tag", "v1")

    def ok(self, command, *args: str) -> str:  # noqa: ANN001
        done = run(command, *args)
        self.assertEqual(done[0], 0, done)
        return done[1]

    def clone(self, *how: str) -> Path:
        git(self.top, "clone", "--quiet", "--branch", "v1", *how, self.origin.as_uri(), "copy")
        copy = self.top / "copy"
        git(copy, "remote", "set-url", "origin", "https://example.com/invented.git")  # as a clone from a server has it
        self.assertEqual(git(copy, "branch", "--list", "main").strip(), "")
        return copy

    def reader(self, copy: Path) -> tuple[GitVersionControl, Source]:
        return GitVersionControl(is_kb_repo=lambda root: Path(root) == copy), Source("app", "code", str(copy / "code"), "main")

    def test_the_branch_of_origin_stands_for_the_missing_local_one(self) -> None:
        copy = self.clone()
        self.ok(fetch.main, "--kb", str(copy / "kb"))
        vcs, source = self.reader(copy)
        tagged = git(copy, "rev-parse", "HEAD").strip()
        self.assertEqual((vcs.fetch(source), vcs.head(source), vcs.settled_head(source)), ((True, tagged), tagged, f"{tagged}:code"))
        self.assertTrue(vcs.exists(source, "main", "b.py"))

    def test_a_local_branch_wins(self) -> None:
        copy = self.clone()
        git(copy, "checkout", "--quiet", "-b", "main")
        commit(copy, {"code/b.py": "B = 2\n"})
        vcs, source = self.reader(copy)
        self.assertEqual(vcs.head(source), git(copy, "rev-parse", "refs/heads/main").strip())

    def test_without_either_branch_the_command_is_named(self) -> None:
        copy = self.clone("--single-branch")
        vcs, source = self.reader(copy)
        done, why = vcs.fetch(source)
        self.assertFalse(done, why)
        self.assertIn("branch/commit 'main' not found", why)
        self.assertIn("fetch origin +refs/heads/main:refs/remotes/origin/main", why)
        git(copy, "fetch", "--quiet", self.origin.as_uri(), "+refs/heads/main:refs/remotes/origin/main")
        self.assertEqual(self.reader(copy)[0].head(source), git(copy, "rev-parse", "HEAD").strip())

    def test_another_repository_is_not_read_from_the_fetched_branch(self) -> None:
        copy = self.clone()
        with self.assertRaises(RuntimeError):
            GitVersionControl(is_kb_repo=lambda root: False).head(Source("app", "code", str(copy / "code"), "main"))


if __name__ == "__main__":
    unittest.main()
