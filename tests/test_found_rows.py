"""The rules on what a question found, without a wiki."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.domain.found_rows import by_name_first  # noqa: E402

HELD = {"row": {"orders": 2.0}, "other": {"refund": 1.0, "window": 1.0}, "both": {"orders": 2.0, "refund": 1.0, "window": 1.0}}


class ByNameFirst(unittest.TestCase):
    def judged(self, strong: list[str], **given):
        given = {"names": {"orders"}, "longer": {}, "called": set(), "led_to": {}, **given}
        return by_name_first(dict.fromkeys(strong, 1.0), {}, HELD, ["orders", "refund", "window"], sorted(HELD if "both" in strong else HELD.keys() - {"both"}), **given)

    def test_without_the_name_it_is_no_answer_when_a_row_is_called_so(self) -> None:
        strong, weak, sides = self.judged(["other", "both"], called={"row"})
        self.assertEqual((strong, weak, sides), ({"both": 1.0, "row": 1.0}, {"other": ["refund", "window"]}, None))

    def test_what_a_concept_led_to_needs_no_name(self) -> None:
        self.assertEqual(set(self.judged(["other"], called={"row"}, led_to={"other": 1.0})[0]), {"other", "row"})

    def test_a_longer_name_is_never_the_answer(self) -> None:
        strong, weak, _ = self.judged(["both"], longer={"both": "orders_old"})
        self.assertEqual((strong, weak), ({}, {"both": ["orders", "refund", "window"]}))

    def test_a_name_here_and_the_rest_there_are_two_sides(self) -> None:
        strong, _, sides = self.judged(["other"])
        self.assertEqual((sides, strong), ((["row"], ["other"]), {"row": 2.0, "other": 2.0}))


if __name__ == "__main__":
    unittest.main()
