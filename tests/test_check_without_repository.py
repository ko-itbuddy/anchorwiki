"""`check.py` when the folder of a code source lies in no git repository."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from scripts import build, check  # noqa: E402
from test_peers import run  # noqa: E402


class NoRepositoryTest(unittest.TestCase):
    def test_the_source_is_named_once_for_a_check_and_the_other_checks_run(self) -> None:
        top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(
            os.environ, GUNGYE_WIKI_CONFIG_DIR=str(top / "c"), GUNGYE_WIKI_CACHE_DIR=str(top / "k"), GIT_CEILING_DIRECTORIES=str(top)))
        shutil.copytree(ROOT / "examples" / "shop", top / "shop", ignore=shutil.ignore_patterns("kb.db*", ".state"))
        kb = str(top / "shop" / "kb")
        code, said = run(build, "--kb", kb)[:2]
        self.assertEqual(code, 0, said)
        code, said = run(check, "--kb", kb)[:2]
        self.assertEqual(code, 1, said)
        self.assertNotIn("Traceback", said)
        named = [line for line in said.splitlines() if line.startswith("FAIL") and "not a git repository" in line]
        self.assertEqual([line.split()[1] for line in named], ["C7_evidence_current", "C15_sources_indexed"], said)
        self.assertRegex(named[0], r"source 'shop-code' was not checked \(\d+ piece\(s\) of evidence\)")
        self.assertRegex(named[1], r"shop-code: .*git init.*git commit")
        self.assertRegex(said, r"(?m)^ok +C8_")  # nothing is said of evidence that nobody could look at
        for name in ("C1_", "C7_", "C14_", "C16_", "C19_", "C21_"):
            self.assertRegex(said, rf"(?m)^\S+ +{name}")


if __name__ == "__main__":
    unittest.main()
