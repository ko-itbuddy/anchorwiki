"""Whether cited lines stand on the running branch already, told by git from what is cloned here."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.vcs import running_branch  # noqa: E402
from gungye_wiki.application.running_uc import compared_with_running  # noqa: E402
from gungye_wiki.domain.answer_schema import AnswerPacket, CitedFact, EvidencePin, render_answer_markdown  # noqa: E402
from gungye_wiki.domain.model import Source  # noqa: E402
from gungye_wiki.domain.source_state import NOT_THERE, NOT_TOLD  # noqa: E402

OLD, NEW = "def old():\n    return 1", "def fresh():\n    return 2"


class RunningBranchTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name).resolve()
        (self.repo / "app").mkdir()
        self.git("init", "-q", "-b", "main")
        self.commit(OLD + "\n")
        self.git("checkout", "-qb", "develop")
        self.commit(OLD + "\n\n\n" + NEW + "\n")

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=a", "-c", "user.email=a@example.invalid", *args], check=True, capture_output=True)

    def commit(self, text: str) -> None:
        (self.repo / "app" / "a.py").write_text(text, encoding="utf-8", newline="\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "a")

    def row(self, block: str, line: int, path: str = "a.py", branch: str = "develop") -> dict[str, object]:
        anchor = {"commit": "0" * 40, "sha256": hashlib.sha256(block.encode()).hexdigest(), "revision": f"branch {branch}"}
        locator = {"path": path, "line": line, "line_end": line + 1}
        return {"source": "app", "kind": "code", "seq": 0, "locator_json": json.dumps(locator), "anchor_json": json.dumps(anchor)}

    def compared(self, rows: dict[str, dict[str, object]], running: str = "main", **more: str) -> dict[str, tuple[str, str]]:
        source = Source("app", "code", str(self.repo / "app"), settings_json=json.dumps({"running_branch": running, **more}))
        told = compared_with_running({key: [row] for key, row in rows.items()}, {"app": source}, {"code"}, running_branch.files_on)
        return {key: said for (key, _), said in told.items()}

    def test_lines_that_the_running_branch_has_are_not_marked_and_git_is_asked_once(self) -> None:
        rows = {"old": self.row(OLD, 1), "new": self.row(NEW, 5), "file": self.row(OLD, 1, path="b.py")}
        with mock.patch.object(running_branch, "run_git", wraps=running_branch.run_git) as git:
            told = self.compared(rows)
        self.assertEqual(sorted(told), ["file", "new"])
        self.assertEqual({mark for mark, _ in told.values()}, {NOT_THERE})
        self.assertTrue(told["new"][1].startswith("main@"), told["new"])
        self.assertEqual(git.call_count, 1)

    def test_the_mark_goes_once_the_running_branch_has_the_lines(self) -> None:
        self.git("branch", "-f", "main", "develop")
        self.assertEqual(self.compared({"new": self.row(NEW, 5)}), {})

    def test_a_branch_that_is_not_cloned_here_is_said_to_be_unknown(self) -> None:
        mark, why = self.compared({"new": self.row(NEW, 5)}, running="production")["new"]
        self.assertEqual(mark, NOT_TOLD)
        self.assertIn("production", why)

    def test_nothing_is_compared_on_the_running_branch_or_for_an_ended_service(self) -> None:
        self.assertEqual(self.compared({"new": self.row(NEW, 5, branch="main")}), {})
        self.assertEqual(self.compared({"new": self.row(NEW, 5)}, ended="2025-12-01"), {})

    def test_the_answer_says_it_at_the_top_and_on_the_row(self) -> None:
        pin = EvidencePin("app", "code", "a.py:5-6", "git:000", running=NOT_THERE, against="origin/main@abc1234")
        fact = CitedFact("fresh", "function", "fresh", "fresh", "tool-checked", evidence=(pin,))
        out = render_answer_markdown(AnswerPacket("fresh", "kb", "", "", "manual", (), (fact,), ()))
        self.assertIn(f"> **{NOT_THERE}: `fresh`**", out.split("## 1.")[0])
        self.assertIn(f"`app` **[{NOT_THERE}]** |", out)
        self.assertEqual(fact.to_dict()["evidence"][0]["compared_with"], "origin/main@abc1234")


if __name__ == "__main__":
    unittest.main()
