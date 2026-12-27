"""The first search after a change says what a full check says: two files that one path could name."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from first_search_case import FUNCTIONS, FirstSearchCase  # noqa: E402
from living_codec import plant_rows, said_by_files  # noqa: E402


class FirstSearchPathsTest(FirstSearchCase):
    def test_two_files_that_one_path_could_name(self) -> None:
        """The source folder `code` holds `alpha.py` and gets a `code/alpha.py` of its own."""
        inner = FUNCTIONS.format("inner")
        self.push({"code/code/alpha.py": inner}, "inner")
        self.assertEqual(self.nested_states("inner file added"), set())  # `alpha.py` is still the outer one
        self.index()
        self.assertEqual(self.nested_states("indexed"), set())
        self.push({"code/alpha.py": FUNCTIONS.format("alpha").replace("+ 1", "+ 2")}, "outer changes")
        self.assertEqual(self.nested_states("outer changes"), {"changed"})
        self.push({"code/code/alpha.py": inner.replace("+ 1", "+ 3")}, "inner changes")
        self.assertEqual(self.nested_states("inner changes"), {"changed"})
        self.push({"code/code/alpha.py": inner, "code/alpha.py": inner}, "both hold the same text")
        self.nested_states("same text")
        (self.author / "code/code/alpha.py").unlink()
        self.push({}, "inner file deleted, the outer one has its text")
        self.assertIn("gone", self.nested_states("inner deleted"))

    def test_a_path_from_the_root_of_the_repository(self) -> None:
        """An old KB: the path names the outer file until the source has a file of that name."""
        dumps = str(self.kb / "dumps")
        rows = said_by_files(dumps).rows
        for table in ("evidence", "chunk"):
            rows.set_table(table, [{**r, "locator_json": r["locator_json"].replace('"path":"alpha.py"', '"path":"code/alpha.py"')} for r in rows.table(table)])
        plant_rows(dumps, rows)
        self.same("old paths")
        self.assertEqual(self.stale(), set())
        self.push({"docs/other.md": "# Other\n"}, "unrelated")
        kept, full = self.same("unrelated")
        self.assertLess(kept, full)
        for text in (FUNCTIONS.format("alpha"), FUNCTIONS.format("inner")):
            self.push({"code/code/alpha.py": text}, "inner file")
            self.assertEqual(self.nested_states("inner file"), {"changed"})


if __name__ == "__main__":
    unittest.main()
