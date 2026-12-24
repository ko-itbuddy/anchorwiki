"""The first search after a change says what a full check says: other folders, histories and programs."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from first_search_case import FUNCTIONS, FirstSearchCase  # noqa: E402
from test_fresh_read import git  # noqa: E402


class FirstSearchPlacesTest(FirstSearchCase):
    def test_rewritten_history_with_the_same_files(self) -> None:
        self.push({"other/readme.txt": "x"})
        self.same("before")
        git(self.author, "checkout", "-q", "--orphan", "fresh")
        git(self.author, "commit", "-qm", "everything again")
        git(self.author, "push", "-qf", "origin", "HEAD:main")
        few, all_of_them = self.same("same files, other history")
        self.assertNotIn("changed", self.stale())
        self.assertGreater(few, 0)
        self.assertGreater(all_of_them, 10)

    @unittest.skipIf(os.name == "nt", "links need extra rights on Windows")
    def test_the_same_commit_read_from_another_folder(self) -> None:
        self.push({"v1/pay.py": FUNCTIONS.format("pay"), "v2/pay.py": FUNCTIONS.format("pay").replace("b + 1", "b * 2")})
        git(self.user, "pull", "-q")
        live = self.tmp / "live"
        live.symlink_to(self.user / "v1")
        self.ok("add_source", "live", str(live), "--kind", "code", "--branch", "main")
        self.index()
        self.same("v1")
        live.unlink()
        live.symlink_to(self.user / "v2")
        self.same("v2")
        self.assertIn("changed", self.stale())

    @unittest.skipIf(os.name == "nt", "links need extra rights on Windows")
    def test_the_same_file_in_another_folder_with_another_past(self) -> None:
        pay = FUNCTIONS.format("pay")
        nested = "class Old:\n" + "".join(f"    {line}\n" if line else "\n" for line in pay.splitlines())
        self.push({"v1/pay.py": pay, "v2/pay.py": nested})
        git(self.user, "pull", "-q")
        live = self.tmp / "live"
        live.symlink_to(self.user / "v1")
        self.ok("add_source", "live", str(live), "--kind", "code", "--branch", "main")
        self.index()
        self.push({"v2/pay.py": pay})
        self.same("both folders hold the same file now")
        self.assertEqual(self.stale(), set())
        live.unlink()
        live.symlink_to(self.user / "v2")
        self.same("but the recorded commit had another one there")
        self.assertIn("changed", self.stale())

    def test_findings_of_another_program_or_a_shared_folder_do_not_count(self) -> None:
        self.push({"other/readme.txt": "x"})
        with mock.patch("kagkit.adapters.cache.view_cache.program_id", return_value="another version"):
            few, all_of_them = self.same("another version")
        self.assertEqual(few, all_of_them)
        if hasattr(os, "getuid"):
            self.same("own version again")
            self.push({"other/readme.txt": "y"})
            (self.machine / "views").chmod(0o770)
            few, all_of_them = self.same("others can write there")
            self.assertEqual(few, all_of_them)


if __name__ == "__main__":
    unittest.main()
