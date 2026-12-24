"""Who counts as a person at the standard input: a yes is asked for only there."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from scripts._terminal import somebody_there
from tests.test_log_write import Terminal

ROOT = Path(__file__).resolve().parents[1]
ASK = "from scripts._terminal import somebody_there; print(somebody_there())"


class TerminalTest(unittest.TestCase):
    def test_nobody_sits_at_the_null_device_or_a_pipe(self) -> None:
        for given in (subprocess.DEVNULL, subprocess.PIPE):
            with self.subTest(given):
                done = subprocess.run([sys.executable, "-c", ASK], stdin=given, cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
                self.assertEqual((done.returncode, done.stdout.strip()), (0, "False"), done.stderr)

    def test_nobody_sits_where_there_is_no_input_at_all(self) -> None:
        closed = Terminal()
        closed.close()
        for given in (None, closed):
            with self.subTest(given), mock.patch.object(sys, "stdin", given):
                self.assertFalse(somebody_there())

    def test_a_terminal_of_a_test_is_one(self) -> None:
        with mock.patch.object(sys, "stdin", Terminal("y\n")):
            self.assertTrue(somebody_there())

    def test_every_script_asks_here(self) -> None:
        asking = [p.name for p in sorted((ROOT / "scripts").glob("*.py")) if "stdin.isatty" in p.read_text(encoding="utf-8")]
        self.assertEqual(asking, ["_terminal.py"])


if __name__ == "__main__":
    unittest.main()
