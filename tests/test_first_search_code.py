"""The first search after a change says what a full check says: changed code."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from tests.links_here import LINKS, NO_LINKS  # noqa: E402
from first_search_case import FUNCTIONS, GUIDE, FirstSearchCase  # noqa: E402
from test_fresh_read import git  # noqa: E402


class FirstSearchCodeTest(FirstSearchCase):
    def test_only_the_changed_file_is_checked_again(self) -> None:
        self.push({"other/readme.txt": "x"})
        few, all_of_them = self.same("a commit that touches no source")
        self.assertEqual(few, 0)
        self.assertGreater(all_of_them, 10)

        self.push({"code/alpha.py": FUNCTIONS.format("alpha").replace("b + 1", "b + 2")})
        few, all_of_them = self.same("one function changed")
        self.assertIn("changed", self.stale())
        self.assertGreater(few, 0)
        self.assertLess(few, all_of_them / 2)

        (self.notes / "lamp.md").write_text(GUIDE.format("lamp").replace("thirty", "twenty"), encoding="utf-8")
        few, all_of_them = self.same("one document changed")
        self.assertLess(few, all_of_them / 2)

        self.ok("record", "concept", "--json", '{"key":"moneyback","phrase":"money back","confidence":"heuristic"}')
        few, all_of_them = self.same("a row saved")
        self.assertLess(few, all_of_them / 2)

    def test_every_kind_of_code_change(self) -> None:
        alpha = FUNCTIONS.format("alpha")
        self.push({"code/alpha.py": "import os\n\n" + alpha})
        self.same("moved down")
        self.push({"code/beta.py": FUNCTIONS.format("beta").replace("beta_first", "beta_other")})
        self.same("moved file untouched, function renamed elsewhere")
        self.assertIn("gone", self.stale())
        git(self.author, "rm", "-q", "code/gamma.py")
        self.push({"code/alpha.py": alpha}, "file deleted, move undone")
        self.same("file deleted")
        self.push({"code/gamma.py": FUNCTIONS.format("gamma")})
        self.same("file back")
        git(self.author, "mv", "code/gamma.py", "code/delta.py")
        self.push({}, "renamed")
        self.same("file renamed")
        self.index()
        self.same("indexed again")

    @unittest.skipUnless(LINKS, NO_LINKS)
    def test_a_file_replaced_by_a_link(self) -> None:
        (self.author / "code" / "alpha.py").unlink()
        (self.author / "code" / "alpha.py").symlink_to("beta.py")
        self.push({}, "link")
        self.same("file became a link")
        self.assertNotEqual(self.stale(), set())


if __name__ == "__main__":
    unittest.main()
