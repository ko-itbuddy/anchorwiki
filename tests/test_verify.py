"""What tests/verify.py decides by itself; the whole run is tried by hand and in CI's own steps."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests")]

import verify  # noqa: E402


class TestVerify(unittest.TestCase):
    def test_every_command_of_the_ci_checks_is_taken(self) -> None:
        action = (ROOT / ".github/actions/verify/action.yml").read_text(encoding="utf-8")
        found = verify.ci_checks(action)
        self.assertEqual(len(found), len(re.findall(r"uv run scripts/", action)))
        self.assertIn("scripts/security_audit.py --include-git-history", found)
        self.assertIn("scripts/check.py --kb examples/shop/kb", found)

    def test_each_test_is_in_exactly_one_job(self) -> None:
        names = {"test_a.py": [f"test_a.T.test_{i}" for i in range(7)], "test_b.py": ["test_b.T.test_x"], "test_c.py": ["c", "c"]}
        jobs = verify.plan(names, {"test_a.py": 3 * verify.SPLIT_OVER, "test_b.py": 900.0, "test_c.py": 900.0})
        parts = [tests for file, tests in jobs if file == "test_a.py"]
        self.assertEqual(len(parts), 3)
        self.assertEqual(sorted(t for part in parts for t in part), names["test_a.py"])
        self.assertEqual([tests for file, tests in jobs if file != "test_a.py"], [[], []])

    def test_a_private_word_is_told_by_its_place_only(self) -> None:
        diff = ("diff --git a/x.md b/x.md\n--- a/x.md\n+++ b/x.md\n@@ -3,2 +3,3 @@\n same\n-old Quillfeather\n+new\n+by QUILLFEATHER\n"
                "diff --git a/y.md b/y.md\n--- a/y.md\n+++ b/y.md\n@@ -0,0 +1 @@\n+++ quillfeather\n")
        where, read = verify.places_with([re.compile("quillfeather", re.I)], diff, "\x1eabc123\nfix: thanks, Quillfeather\n")
        self.assertEqual((where, read), (["x.md:5", "y.md:1", "message of abc123"], 3))

    def test_the_list_of_private_words_stays_outside_and_is_not_empty(self) -> None:
        with self.assertRaisesRegex(verify.CannotRun, "outside"):
            verify.private_words(ROOT / "README.md", ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "words"
            for text, why in (("# none\n\n", "empty"), ("(quillfeather\n", "cannot be read")):
                file.write_text(text, encoding="utf-8")
                with self.subTest(text=text), self.assertRaisesRegex(verify.CannotRun, why) as told:
                    verify.private_words(file, ROOT)
                self.assertNotIn("quillfeather", str(told.exception))

    @unittest.skipIf(os.name == "nt", "verify.py refuses to run on Windows")
    def test_an_unknown_commit_ends_with_2(self) -> None:
        done = subprocess.run([sys.executable, str(ROOT / "tests/verify.py"), "no-such-commit"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("could not run", done.stderr)


if __name__ == "__main__":
    unittest.main()
