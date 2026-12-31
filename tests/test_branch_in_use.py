"""The branch that runs and the end of a service: said at rows and passages alike, and gone once the branches are merged."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import tests  # noqa: E402, F401 - settings of its own
from test_fresh_read import CODE_V1, GitKBCase, commit_push, git  # noqa: E402

from gungye_wiki.adapters.vcs import worktree_snapshot  # noqa: E402
from gungye_wiki.adapters.system.names_here import folds  # noqa: E402
from gungye_wiki.application.running_uc import beside_rows  # noqa: E402
from gungye_wiki.domain.model import Source  # noqa: E402
from gungye_wiki.domain.relations import with_ended  # noqa: E402
from gungye_wiki.domain.source_state import NOT_THERE  # noqa: E402

FRESH = CODE_V1 + "\n\ndef cancel_order(order):\n    return order\n"
ENDED_ON = "운영 종료 2025-12-01"


class Branches(GitKBCase):
    """`main` runs, `develop` is read and has one function more; both are at origin."""

    def develop(self) -> None:
        git(self.author, "checkout", "-qb", "develop")
        (self.author / "code" / "app.py").write_text(FRESH, encoding="utf-8", newline="\n")
        git(self.author, "commit", "-qam", "cancel")
        git(self.author, "push", "-q", "origin", "develop")

    def merge(self) -> str:
        git(self.author, "checkout", "-q", "main")
        git(self.author, "merge", "-q", "develop")
        git(self.author, "push", "-q", "origin", "main")
        return git(self.author, "rev-parse", "HEAD")


class FetchTest(Branches):
    def prepared(self, in_use: list[tuple[str, str]]) -> list[list[str]]:
        """The git commands of reading `develop`."""
        snapshotter = worktree_snapshot.GitWorktreeSnapshotter(lambda line: self.fail(line))
        self.addCleanup(snapshotter.close)
        place = str(self.user / "code")
        with mock.patch.object(worktree_snapshot, "run_git", wraps=worktree_snapshot.run_git) as run:
            snapshotter.prepare(str(self.kb), [(place, "develop")], in_use)
            snapshotter.snapshot("app", place, "develop", kb_dir=str(self.kb), require_path=True)
        return [call.args[1] for call in run.call_args_list]

    def test_one_request_and_one_fetch_for_what_is_read_and_what_runs(self) -> None:
        self.develop()
        now = self.merge()
        commands = self.prepared([(str(self.user / "code"), "main")])
        asked = [c for c in commands if c[0] in ("ls-remote", "fetch")]
        self.assertEqual([c[0] for c in asked], ["ls-remote", "fetch"], asked)
        self.assertEqual(git(self.user, "rev-parse", "origin/main"), now)

    def test_nothing_more_is_started_when_no_branch_that_runs_is_written(self) -> None:
        self.develop()
        self.merge()
        commands = self.prepared([])
        self.assertEqual([c[0] for c in commands if c[0] in ("ls-remote", "fetch")], ["ls-remote", "fetch"])
        self.assertNotIn("main", " ".join(commands[[c[0] for c in commands].index("fetch")]))
        needed = 10 if folds(self.user) else 11  # where two names can be one file all names are listed, and that also tells of .lfsconfig
        self.assertEqual(len(commands), needed, [c[0] for c in commands])  # no process beside those that read the one branch


    def test_a_wiki_in_the_repository_of_its_source_takes_the_running_branch_with_its_own_fetch(self) -> None:
        self.develop()
        git(self.user, "fetch", "-q")
        git(self.user, "checkout", "-q", "develop")
        self.kb = self.user / "wiki"
        self.kb.mkdir()
        git(self.author, "checkout", "-q", "develop")
        git(self.author, "commit", "-q", "--allow-empty", "-m", "more")
        git(self.author, "push", "-q", "origin", "develop")  # the checkout of the wiki is behind by this one
        now = self.merge()
        commands = self.prepared([(str(self.user / "code"), "main")])
        self.assertEqual([c[0] for c in commands if c[0] in ("ls-remote", "fetch")], ["ls-remote", "fetch"])
        self.assertEqual(git(self.user, "rev-parse", "origin/main"), now)
        self.assertEqual(git(self.user, "rev-list", "--count", "HEAD..origin/develop"), "1")  # and the warning has what it needs


class SaidBesideTest(unittest.TestCase):
    EV = {"row_key": "node:a", "seq": 0, "source": "app", "kind": "code", "locator_json": "{}", "anchor_json": "{}"}

    def test_git_is_not_asked_when_no_branch_that_runs_is_written_and_an_end_is_dated(self) -> None:
        sources = {"app": Source("app", "code", "."), "old": Source("old", "code", ".", settings_json='{"ended": "2025-12-01"}')}
        files_on = mock.Mock()
        pack = mock.Mock(evidence_kinds={"code": mock.Mock(adapter="code")})
        said = beside_rows([self.EV, {**self.EV, "row_key": "node:b", "source": "old"}], sources, pack, files_on)
        files_on.assert_not_called()
        self.assertEqual(said.of(self.EV), "")
        self.assertEqual(said.of({**self.EV, "row_key": "node:b", "source": "old"}), f" [{ENDED_ON}]")
        self.assertTrue(said.gone([{"source": "old"}]))
        self.assertFalse(said.gone([{"source": "old"}, self.EV]))

    def test_rows_and_callers_of_an_ended_service_stand_below_with_the_date(self) -> None:
        items = [{"id": "x", "source": "old"}, {"id": "y", "source": "app"}]
        relations = [{"id": "of_old", "source": "old", "groups": []}, {"id": "api", "groups": [{"items": items}]}]
        told = with_ended(relations, {"old": ENDED_ON})
        self.assertEqual([one["id"] for one in told], ["api", "of_old"])
        self.assertEqual([(i["id"], i.get("ended")) for i in told[0]["groups"][0]["items"]], [("y", None), ("x", ENDED_ON)])


class FromDevelopmentToTheEndTest(Branches):
    def said(self) -> list[str]:
        return [self.ok("query", "cancel_order"), self.ok("query", "--quick", "cancel_order"), self.ok("answer", "cancel_order")]

    def add(self, name: str, folder: str, *more: str) -> None:
        self.ok("add_source", name, str(self.user / folder), "--kind", "code", "--branch", "develop", *more)

    def test_marked_until_merged_and_updated_then_ended_with_its_date(self) -> None:
        (self.author / "old").mkdir()  # "aaa" sorts before "app": only the end of its service puts it below
        commit_push(self.author, {"old/legacy.py": "def cancel_order(order):\n    return None\n"}, "legacy")
        self.develop()
        git(self.user, "pull", "-q")
        self.add("app", "code", "--running-branch", "main")
        self.add("aaa", "old")
        self.ok("update", "--no-map")
        for out in self.said():
            self.assertIn(NOT_THERE, out)
        now = self.merge()
        self.ok("update", "--no-map")
        self.assertEqual(git(self.user, "rev-parse", "origin/main"), now)
        for out in self.said():
            self.assertIn("cancel_order", out)
            self.assertNotIn(NOT_THERE, out)
        self.add("aaa", "old", "--ended", "2025-12-01")
        self.ok("update", "--no-map")
        for out in self.said():
            self.assertIn("운영 종료 2025-12-01", out)
            self.assertLess(out.index("fn.app/app.py::cancel_order"), out.index("fn.aaa/legacy.py::cancel_order"), out)


if __name__ == "__main__":
    unittest.main()
