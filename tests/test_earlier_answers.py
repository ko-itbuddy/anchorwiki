"""An answer goes to the open place it was given for, or the question is asked again."""

from __future__ import annotations

import unittest

import tests  # noqa: F401 - settings of its own
from gungye_wiki.domain.earlier_answers import Place, still_answered

AT, ELSEWHERE = ("fn.a", "one"), ("fn.a", "two")
R, W, E = "reads", "writes", "reads or writes"


class EarlierAnswersTest(unittest.TestCase):
    def test_which_place_keeps_its_answer(self) -> None:
        for name, stored, drawn, wanted in (
            ("the same relation", [("a", AT, R, R)], [("x", AT, R)], {"x": "a"}),
            ("a wider question", [("a", AT, R, R)], [("x", AT, E)], {"x": "a"}),
            ("a narrower question", [("a", AT, E, W)], [("x", AT, W)], {"x": "a"}),
            ("an answer that does not fit", [("a", AT, R, R)], [("x", AT, W)], {}),
            ("another statement", [("a", AT, R, R)], [("x", ELSEWHERE, R)], {}),
            ("two places, by relation", [("a", AT, W, W), ("b", AT, R, R)], [("x", AT, R), ("y", AT, W)], {"x": "b", "y": "a"}),
            ("one by relation, the other is left", [("a", AT, W, W), ("b", AT, R, R)], [("x", AT, E), ("y", AT, W)], {"x": "b", "y": "a"}),
            ("two answers for one place", [("a", AT, W, W), ("b", AT, R, R)], [("x", AT, E)], {}),
            ("one answer for two places", [("a", AT, E, R)], [("x", AT, E), ("y", AT, E)], {}),
            ("two of the same relation", [("a", AT, R, R), ("b", AT, R, R)], [("x", AT, R), ("y", AT, R)], {}),
            ("a place without an answer takes part", [("a", AT, W, W), ("b", AT, R, "")], [("x", AT, E)], {}),
            ("nothing was answered", [("a", AT, R, "")], [("x", AT, R)], {}),
        ):
            with self.subTest(name):
                self.assertEqual(still_answered([Place(*p) for p in stored], [Place(*p) for p in drawn]), wanted)


if __name__ == "__main__":
    unittest.main()
