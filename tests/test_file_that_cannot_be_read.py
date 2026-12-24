"""One file that cannot be read stops nothing else: it is named with the reason, and the other sources are stored."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from scripts import add_source, fetch, ingest, init, update
from tests.test_peers import run

ROOT = Path(__file__).resolve().parents[1]
CLOSES = os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() != 0


class FileThatCannotBeReadTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, KAG_CONFIG_DIR=str(self.top / "c"), KAG_CACHE_DIR=str(self.top / "k")))
        self.kb = self.top / "kb"
        self.write("first/odd.md", "Ten days a year are holidays.")
        self.write("first/good.md", "The court has four trees.")
        self.write("second/rules.md", "The lamp shines at night.")
        for command, *args in ((init, "--pack", str(ROOT / "packs/policy-docs")), (add_source, "first", str(self.top / "first"), "--kind", "doc"),
                               (add_source, "second", str(self.top / "second"), "--kind", "doc"), (fetch,)):
            self.assertEqual(self.run_it(command, *args)[0], 0)

    def write(self, name: str, text: str, encoding: str = "utf-8") -> None:
        (self.top / name).parent.mkdir(exist_ok=True)
        (self.top / name).write_bytes(f"# Rules\n\n{text}\n".encode(encoding))

    def run_it(self, command, *args: str) -> tuple[int, str]:
        done = run(command, *args, "--kb", str(self.kb))
        return done[0], "".join(map(str, done[1:]))

    def pieces(self) -> str:
        file = self.kb / "dumps" / "chunk.sql"
        return file.read_text(encoding="utf-8") if file.exists() else ""

    def told_once(self, out: str, *words: str) -> None:
        lines = [line for line in out.splitlines() if "odd.md" in line]
        self.assertEqual(len(lines), 1, out)
        for word in ("first", "ingest", *words):
            self.assertIn(word, lines[0])
        self.assertNotIn("Traceback", out)
        self.assertNotIn("codec", out)

    def test_a_file_in_another_encoding_the_first_time(self) -> None:
        self.write("first/odd.md", "휴가는 열흘입니다.", "cp949")
        code, out = self.run_it(ingest)
        self.assertEqual(code, 1, out)
        self.told_once(out, "UTF-8")
        self.assertIn("four trees", self.pieces())
        self.assertIn("lamp shines", self.pieces())

    def test_what_was_read_from_it_before_stays(self) -> None:
        self.assertEqual(self.run_it(ingest)[0], 0)
        self.write("first/odd.md", "휴가는 열흘입니다.", "cp949")
        self.write("second/rules.md", "The lamp is broken.")
        for command in (ingest, update):
            with self.subTest(command.__name__):
                code, out = self.run_it(command)
                self.assertEqual(code, 1, out)
                self.told_once(out, "UTF-8")
                for text, there in (("Ten days", True), ("four trees", True), ("lamp is broken", True), ("lamp shines", False)):
                    self.assertEqual(text in self.pieces(), there, text)

    @unittest.skipUnless(CLOSES, "chmod closes no file on Windows, and none to the administrator")
    def test_a_closed_file(self) -> None:
        self.assertEqual(self.run_it(ingest)[0], 0)
        self.write("second/rules.md", "The lamp is broken.")
        (self.top / "first/odd.md").chmod(0)
        code, out = self.run_it(ingest)
        self.assertEqual(code, 1, out)
        self.told_once(out, "permission")
        for text in ("Ten days", "four trees", "lamp is broken"):
            self.assertIn(text, self.pieces())

    def test_a_source_of_which_nothing_could_be_read_is_not_called_empty(self) -> None:
        (self.top / "first/good.md").unlink()
        self.write("first/odd.md", "휴가는 열흘입니다.", "cp949")
        code, out = self.run_it(ingest)
        self.assertEqual(code, 1, out)
        self.told_once(out, "UTF-8")
        self.assertNotIn("no text was found", out)
        self.assertIn("lamp shines", self.pieces())

    def test_pieces_that_name_no_file_stay_unless_a_new_one_takes_their_place(self) -> None:
        self.write("law/a.md", "## 제1조 목적\n\nThe bridge opens at noon.")
        self.write("law/odd.md", "## 제2조 정의\n\nThe harbour is closed in winter.")
        self.assertEqual(self.run_it(add_source, "law", str(self.top / "law"), "--kind", "law")[0], 0)
        self.assertEqual((self.run_it(fetch)[0], self.run_it(ingest)[0]), (0, 0))
        self.assertIn("harbour is closed", self.pieces())
        self.write("law/a.md", "## 제1조 목적\n\nThe bridge opens at dawn.")
        self.write("law/odd.md", "휴가는 열흘입니다.", "cp949")
        self.write("second/rules.md", "The lamp is broken.")
        code, out = self.run_it(ingest)
        self.assertEqual(code, 1, out)
        self.assertIn("UTF-8", out)
        for text, there in (("harbour is closed", True), ("opens at noon", False), ("opens at dawn", True), ("lamp is broken", True)):
            self.assertEqual(text in self.pieces(), there, text)


if __name__ == "__main__":
    unittest.main()
