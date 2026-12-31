"""What is said behind the name of a source, for each thing that somebody has or has not written of it."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.domain.answer_schema import AnswerPacket, render_answer_markdown, with_ended_callers  # noqa: E402
from gungye_wiki.domain.relations import grouped  # noqa: E402
from gungye_wiki.domain.source_state import said_of_source  # noqa: E402

UNKNOWN = "(운영 상태 모름)"


class SaidOfSourceTest(unittest.TestCase):
    def test_a_repository_of_which_nothing_is_written_is_unknown(self) -> None:
        self.assertEqual(said_of_source("main", {}), f" (branch main) {UNKNOWN}")
        self.assertEqual(said_of_source("", {"repository": {"address": "https://example.invalid/a/b"}}), f" {UNKNOWN}")

    def test_nothing_is_unknown_once_the_running_branch_or_the_end_is_written(self) -> None:
        for settings in ({"running_branch": "main"}, {"ended": "2025-12-01"}):
            self.assertNotIn("모름", said_of_source("main", settings))

    def test_a_folder_of_which_no_repository_is_known_says_nothing(self) -> None:
        self.assertEqual(said_of_source("", {}), "")



class EndedCallerTest(unittest.TestCase):
    """A caller that stands in the code of an ended service says so on its line."""

    def test_only_the_callers_of_the_ended_source_are_marked(self) -> None:
        items = [{"id": f"fn:{name}", "source": name, "place": "a.py:1", "confidence": "heuristic"} for name in ("shop", "old")]
        groups = grouped([{"rel": "calls", "direction": "in", "why": "", "item": item, "other": item["id"]} for item in items], {}, {})
        one = {"id": "api:pay", "type": "api", "label": "pay", "place": "", "confidence": "heuristic", "groups": groups}
        packet = AnswerPacket("pay", "kb", "", "", "manual", (), (), (), relations=(one,), ended=(("old", "운영 종료 2025-12-01"),))
        lines = render_answer_markdown(with_ended_callers(packet)).splitlines()
        marked = {name: "[운영 종료 2025-12-01]" in next(line for line in lines if f"`fn:{name}`" in line) for name in ("shop", "old")}
        self.assertEqual(marked, {"shop": False, "old": True})


if __name__ == "__main__":
    unittest.main()
