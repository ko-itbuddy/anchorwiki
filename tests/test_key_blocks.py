"""An invented key in many layouts of a log: its body is hidden, what follows it stays, and no row of odd signs takes long."""

from __future__ import annotations

import random
import string
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT)]

import tests  # noqa: E402, F401 - settings of its own
from kagkit.domain.redaction import mask_output  # noqa: E402

HEAD = "-----BEGIN PRIVATE" + " KEY-----"
END = HEAD.replace("BEGIN", "END")
FRONTS = ("", "  ", "> ", "+", "12: ", "2026-12-24 09:00:01 INFO ", "web_1  | ", "src/a.txt:12: ", '"', "[pod/x] ", "\t* ")
BACKS = ("", "\r", '\\n"', " <- here", ",")
AFTER = ("FAIL this line stays", "ok " + "a1b2c3d4e5" * 4, "at src/kagkit/domain/x.py:12")
# Each row is named before it is masked, so that a run that is stopped says which one it was.
ROWS = r"""
import random, sys
from kagkit.domain.redaction import mask_output
head, end = sys.argv[1:]
signs = ["\n", "\n", "\t", "\r", " ", "|", ">", "+", "1", "12:", "=", "AbCd", "A" * 16, "A" * 48, "a1" * 24, "Version:", "DEK-Info: x",
         "\\n", '"', "-", head, end, "_", "sk-", "xyz=AbCd", "x"]
r = random.Random(5)
rows = [unit * 40 for unit in ("\r\n", "\n\t\n\t\r", "\n|\r\n", "\r\n1\n\n")]
rows += ["".join(r.choice(signs) for _ in range(r.randint(1, 5))) * 40 for _ in range(3000)]
rows += [(unit * 1_000_000)[:1_000_000] for unit in ("A" * 47 + " ", "Version: ", "xyz=AbCd ", "\r\n", "12: ")]
for row in rows:
    print(ascii(row[:60]), flush=True)
    for last in ("\nx!", "\n" + end):
        mask_output(head + "\n" + row + last)
print("all")
"""


class TestKeyBlocks(unittest.TestCase):
    def test_the_body_is_hidden_and_what_follows_stays(self) -> None:
        r = random.Random(3)
        for kind in ("PRIVATE", "RSA PRIVATE", "OPENSSH PRIVATE"):
            head, end = HEAD.replace("PRIVATE", kind), END.replace("PRIVATE", kind)
            for width in (64, 70, 76):
                for front in FRONTS:
                    for back in BACKS:
                        for whole in (True, False):
                            body = ["".join(r.choices(string.ascii_letters + string.digits + "+/", k=width)) for _ in range(5)]
                            lines = [head, *body, *(["AbCdEfGhIjKlMnOpQrSt==", end] if whole else [])]
                            said = mask_output("\n".join(["before", *(front + line + back for line in lines), *AFTER]) + "\n")
                            with self.subTest(kind=kind, width=width, front=front, back=back, whole=whole):
                                self.assertEqual([line for line in body if line[:30] in said], [])
                                self.assertEqual([line for line in ("before", *AFTER) if line not in said], [])

    def test_the_short_last_line_of_a_key_in_a_comment(self) -> None:
        """What stands in front may hold signs or letters that a key has too; the first line tells what it is."""
        body, last = "Ab1/" * 16, "Qw7Er5Ty3Ui1Op2As4Df"
        for front in (*FRONTS, "// ", "//", "  // ", "/// ", "# ", "-- ", "rem ", "REM\t", "dnl "):
            for short in (last, last[:9] + "="):
                for whole in ([front + END], [], [front.rstrip(), front + END]):
                    if short != last and whole != [front + END]:
                        continue  # so short a line is taken for one of the key only right above its end
                    for gap in ([], [front.rstrip()], [front]):
                        text = "\n".join(["before", front + HEAD, *gap, front + body, front + body, front + short, *whole, *AFTER])
                        with self.subTest(front=front, short=short, whole=whole, gap=gap):
                            said = mask_output(text + "\n")
                            self.assertEqual([line for line in (body, short) if line in said], [])
                            self.assertEqual([line for line in ("before", *AFTER) if line not in said], [])

    def test_no_row_of_odd_signs_takes_long(self) -> None:
        try:
            done = subprocess.run([sys.executable, "-c", ROWS, HEAD, END], cwd=ROOT, capture_output=True, text=True, check=False, timeout=120)
        except subprocess.TimeoutExpired as late:
            said = late.stdout or b""
            self.fail(f"does not end below a key head: {(said if isinstance(said, str) else said.decode()).splitlines()[-1:]}")
        self.assertEqual((done.returncode, done.stdout.splitlines()[-1:]), (0, ["all"]), done.stderr)


if __name__ == "__main__":
    unittest.main()
