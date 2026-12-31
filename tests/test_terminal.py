"""Who counts as a person at the standard input: a yes is asked for only there."""

from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from gungye_wiki.adapters import installation
from scripts import self as own
from scripts._terminal import answered, somebody_there
from tests.test_log_write import Terminal

ROOT = Path(__file__).resolve().parents[1]
ASK = "from scripts._terminal import somebody_there; print(somebody_there())"


class Keys(io.BytesIO):
    def isatty(self) -> bool:
        return True


def typed_bytes(*lines: bytes) -> io.TextIOWrapper:
    """A terminal that hands over these bytes: what an input method leaves behind may be no text."""
    return io.TextIOWrapper(Keys(b"".join(line + b"\n" for line in lines)), encoding="utf-8")


class AnsweredTest(unittest.TestCase):
    def ask(self, *lines: bytes, wanted: str = "y") -> list[str]:
        self.said = io.StringIO()
        with mock.patch.object(sys, "stdin", typed_bytes(*lines)):
            return [answered("? ", wanted=wanted, file=self.said) for _ in range(3)]

    def test_what_cannot_be_read_is_no_answer_and_is_asked_again(self) -> None:
        self.assertEqual(self.ask(b"\xe3", "ㅛ".encode(), b"y", b"all"), ["y", "all", ""])  # then the input ends: a no
        self.assertEqual(self.said.getvalue().count("Not understood"), 2)

    def test_a_key_in_other_letters_can_be_typed(self) -> None:
        self.assertEqual(self.ask(b"\xe3", "node:주문".encode(), wanted="node:주문"), ["node:주문", "", ""])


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

    def test_who_does_not_see_the_text_agrees_to_nothing(self) -> None:
        with open(os.devnull, "w", encoding="utf-8") as nowhere, mock.patch.object(sys, "stdin", Terminal()), mock.patch.object(installation, "set_auto") as kept:
            for shown in (nowhere, None):
                with self.subTest(shown), mock.patch.object(sys, "stdout", shown), mock.patch.object(sys, "stderr", io.StringIO()):
                    self.assertEqual(own._auto(ROOT, on=True), 1)
        kept.assert_not_called()

    def test_every_script_asks_here(self) -> None:
        asking = [p.name for p in sorted((ROOT / "scripts").glob("*.py")) if re.search(r"std(in|out)\.isatty", p.read_text(encoding="utf-8"))]
        self.assertEqual(asking, ["_output.py"])  # it asks how to print, not whether a person agrees


if __name__ == "__main__":
    unittest.main()
