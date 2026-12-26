"""What a person does with a new wiki, from the first command to the answer on the computer of somebody else."""

from __future__ import annotations

import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from scripts import answer, update  # noqa: E402
from tests.test_fresh_read import git  # noqa: E402
from tests.two_computers import WORD, TwoComputers  # noqa: E402


class TheWholeWayTest(TwoComputers):
    def test_somebody_else_gets_the_same_answer(self) -> None:
        said = b"".join(path.read_bytes() for path in (self.home / "one" / "wiki").rglob("*.sql"))
        self.assertIn(b"obligation.shelf", said)
        self.assertNotIn(WORD.encode(), said)
        self.clone("two", "rules", "wiki")
        self.does("two", update)
        self.assertEqual(self.does("two", answer, WORD), self.does("one", answer, WORD))
        self.assertEqual(git(self.home / "two" / "wiki", "status", "--porcelain"), "")

    def test_without_the_original_the_answer_says_that_its_text_is_not_here(self) -> None:
        self.clone("three", "wiki")
        told = self.does("three", answer, WORD)
        self.assertIn("(1 passages have no text here and were not searched)", told)
        self.assertIn("`rules` 1개 (소스의 폴더가 이 컴퓨터에 없음)", told)
        self.assertIn("rules, not on this computer: put it at ../../rules", told)
        self.assertNotIn("obligation.shelf", told)
        self.assertIn("loans.md", self.does("three", answer, "shorter loan"))  # the place of a fact is told all the same
        shutil.copytree(self.home / "one" / "rules", self.home / "three" / "rules")
        self.assertIn(f"The {WORD} shelf", self.does("three", answer, WORD))


if __name__ == "__main__":
    unittest.main()
