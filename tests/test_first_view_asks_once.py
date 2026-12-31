"""What is the same for all evidence of a source is asked once in a command, and never believed for longer than it holds."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from gungye_wiki.adapters.evidence import folder_first as module  # noqa: E402
from gungye_wiki.adapters.vcs import git_facts  # noqa: E402
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.domain.model import Anchor, Drift, DriftStatus, Locator, Source  # noqa: E402
from gungye_wiki.domain.not_seen import FOLDER_AWAY  # noqa: E402

HERE, IT = Locator("doc", {}), Anchor("doc", {})


class Reader:
    status, before = DriftStatus.SAME, staticmethod(lambda: None)

    def is_current(self, src, loc, gye) -> Drift:
        self.before()
        return Drift(status=self.status, detail="")


class AskedOnce(unittest.TestCase):
    def setUp(self) -> None:
        self.place = Path(self.enterContext(tempfile.TemporaryDirectory())) / "docs"
        self.place.mkdir()
        (self.place / "a.md").write_text("x", encoding="utf-8")
        self.source, self.reader = Source("docs", "doc", str(self.place)), Reader()
        self.adapter = module.folder_first(self.reader)

    def look(self) -> Drift:
        return self.adapter.is_current(self.source, HERE, IT)

    def test_the_folder_is_looked_at_once_in_a_command(self) -> None:
        with mock.patch.object(module, "is_empty", wraps=module.is_empty) as asked:
            with git_facts.command_scope():
                self.assertEqual({self.look().status for _ in range(50)}, {DriftStatus.SAME})
                self.assertEqual(asked.call_count, 1)
                git_facts.forget()  # a fetch, or a snapshot that begins
                self.look()
            self.assertEqual(asked.call_count, 2)
            self.look()  # outside a command nothing is remembered
            self.assertEqual(asked.call_count, 3)

    def test_a_folder_that_goes_away_meanwhile_is_not_gone(self) -> None:
        with git_facts.command_scope():
            self.look()
            self.reader.status, self.reader.before = DriftStatus.GONE, lambda: shutil.rmtree(self.place, ignore_errors=True)
            found = self.look()
        self.assertEqual((found.status, found.detail), (DriftStatus.UNCHECKED, f"docs: {FOLDER_AWAY}"))

    def test_a_file_that_is_gone_is_gone(self) -> None:
        self.reader.status = DriftStatus.GONE
        with git_facts.command_scope():
            self.assertEqual(self.look().status, DriftStatus.GONE)

    def test_the_state_of_the_folder_is_looked_at_each_time(self) -> None:
        """It is compared before and after the check, so that a change during the check is not kept."""
        self.reader.state = lambda src: "1"
        with git_facts.command_scope():
            self.assertEqual(self.adapter.state(self.source), "1")
            shutil.rmtree(self.place)
            self.assertIsNone(self.adapter.state(self.source))

    def test_the_commit_of_a_snapshot_is_asked_once_until_a_snapshot_begins(self) -> None:
        asked, commits = [], ["a" * 40, "b" * 40]
        vcs = GitVersionControl(lambda root: (asked.append(root), commits[0])[1])
        with git_facts.command_scope():
            self.assertEqual({vcs._pinned(self.place) for _ in range(50)}, {"a" * 40})
            self.assertEqual(len(asked), 1)
            commits.pop(0)
            git_facts.forget()
            self.assertEqual(vcs._pinned(self.place), "b" * 40)


if __name__ == "__main__":
    unittest.main()
