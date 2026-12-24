"""What is said behind the name of a source, for each thing that somebody has or has not written of it."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kagkit.domain.source_state import said_of_source  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
