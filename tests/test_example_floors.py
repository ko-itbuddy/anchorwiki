"""Each example wiki, as it is committed, answers its own question sets at least as well as the floors in them say."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import eval as eval_script
from tests.test_peers import run

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SETS = ("eval.json", "eval.dev.json")  # eval.blind.json is never read by a test: once read it measures nothing
CHECKED = ("shop", "town-library")


class ExampleFloorsTest(unittest.TestCase):
    def meets_its_floors(self, example: str) -> None:
        """eval.py with the sources on a copy, so that the folder of the example is not written."""
        top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, {"KAG_CONFIG_DIR": str(top / "config"), "KAG_CACHE_DIR": str(top / "cache")}))
        copy = top / example
        shutil.copytree(EXAMPLES / example, copy, ignore=shutil.ignore_patterns("kb.db*", ".state"))  # what git does not hold
        sets = [word for name in SETS for word in ("--eval", str(copy / name))]
        code, said = run(eval_script, "--kb", str(copy / "kb"), *sets)
        self.assertEqual(code, 0, said)

    def test_shop(self) -> None:
        self.meets_its_floors("shop")

    def test_town_library(self) -> None:
        self.meets_its_floors("town-library")

    def test_no_example_with_a_set_is_left_out(self) -> None:
        self.assertEqual(sorted({path.parent.name for name in SETS for path in EXAMPLES.glob(f"*/{name}")}), list(CHECKED))


if __name__ == "__main__":
    unittest.main()
