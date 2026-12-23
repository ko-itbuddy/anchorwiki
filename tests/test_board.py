"""The board says who does what: its column comes from the issue and its pull requests, never from a hand."""

from __future__ import annotations

import importlib.util
import re
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("sync_board", ROOT / ".github" / "board" / "sync_board.py")
assert _spec and _spec.loader
board = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(board)


def said(*comments: tuple[str, str, str]) -> dict:
    return {"comments": {"nodes": [{"author": {"login": who}, "authorAssociation": role, "body": body} for who, role, body in comments]}}


class TestBoard(unittest.TestCase):
    def test_the_column_follows_the_issue_and_its_pull_requests(self) -> None:
        for taken, opened, merged, want in (
            (False, {}, set(), board.TODO), (True, {}, set(), board.DOING), (True, {5: False}, set(), board.DOING),
            (True, {5: True}, set(), board.CHECK), (True, {}, {5}, board.MERGED), (True, {5: True}, {5}, board.CHECK), (False, {6: True}, {6}, board.TODO),
        ):
            with self.subTest(taken=taken, opened=opened, merged=merged):
                self.assertEqual(board.column(5, taken, opened, merged), want)

    def test_the_last_word_of_the_team_counts(self) -> None:
        for comments, want in (
            ([("a", "COLLABORATOR", "제가 할게요")], ("take", "a")),
            ([("a", "OWNER", "제가 할게요."), ("a", "OWNER", "그만할게요. 여기까지 했습니다")], ("drop", "a")),
            ([("a", "OWNER", "제가 할게요"), ("b", "COLLABORATOR", "좋습니다")], ("take", "a")),
            ([("a", "NONE", "제가 할게요")], ("", "")),
            ([("a", "OWNER", "맡으실 거면 「제가 할게요」라고 남겨 주세요")], ("", "")),
            ([], ("", "")),
        ):
            with self.subTest(comments=comments):
                self.assertEqual(board.claim(said(*comments)), want)

    def test_which_issue_a_pull_request_names(self) -> None:
        text = "- 묶습니다. Closes #12\n\n## 이슈 / Issue\n- #51\n\nRefs #7, see #9"
        self.assertEqual(board.CLOSES.findall(text), ["12"])
        self.assertEqual(board.REFERS.findall(text), ["51", "7"])

    def test_the_workflow_runs_nothing_of_a_pull_request(self) -> None:
        text = (ROOT / ".github" / "workflows" / "board.yml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"(?m)^ +ref: (.*)$", text), ["main"])
        self.assertEqual(set(re.findall(r"\$\{\{ (.*?) \}\}", text)), {"github.token", "secrets.BOARD_TOKEN"})
        self.assertEqual(re.findall(r"(?m)^  ([\w-]+): (read|write)$", text), [("contents", "read"), ("issues", "write"), ("pull-requests", "read")])
        self.assertIn("\n    environment: board\n", text)


if __name__ == "__main__":
    unittest.main()
