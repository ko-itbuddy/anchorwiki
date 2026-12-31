"""The files that a wiki folder brings with it: which are read, and how their words stand in our own lines."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.kept_files import read_kept
from gungye_wiki.adapters.questions_file import QuestionsFile
from gungye_wiki.application.eval_uc import parse_set
from gungye_wiki.application.move_wiki_uc import PARTS
from gungye_wiki.domain.told import as_typed, has_control


def link(at: Path, to: Path) -> None:
    try:
        at.symlink_to(to, target_is_directory=to.is_dir())
    except OSError as exc:
        raise unittest.SkipTest(f"no links here: {exc}") from exc


class KeptFiles(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.kb = Path(folder.name) / "kb"
        self.kb.mkdir()
        self.other = Path(folder.name) / "other.txt"
        self.other.write_text("a line of another file\n", encoding="utf-8")
        self.question = {"question": "who must log in", "expected": ["art.login"]}

    def test_a_file_is_read_and_a_link_or_a_folder_in_its_place_is_not(self) -> None:
        (self.kb / "a.txt").write_bytes(b"one\r\ntwo\n")
        self.assertEqual(read_kept(self.kb, "a.txt"), "one\ntwo\n")
        (self.kb / "folder").mkdir()
        link(self.kb / "linked.txt", self.other)
        link(self.kb / "up", self.other.parent)
        for name in ("linked.txt", "up/other.txt", "folder"):
            with self.subTest(name), self.assertRaises(ValueError):
                read_kept(self.kb, name)
        with self.assertRaises(ValueError):
            read_kept(self.kb, "a.txt", most=3)
        with self.assertRaises(FileNotFoundError):
            LocalFS().read_kept(str(self.kb), "kb.toml")

    def test_questions_are_neither_read_nor_kept_where_a_file_is_a_link(self) -> None:
        for name in (".gitattributes", "questions.jsonl"):
            with self.subTest(name):
                link(self.kb / name, self.other)
                kept = QuestionsFile(self.kb)
                with self.assertRaisesRegex(ValueError, "is a link"):
                    kept.read()
                with self.assertRaisesRegex(ValueError, "is a link"):
                    kept.keep([self.question])
                self.assertTrue((self.kb / name).is_symlink())
                self.assertEqual(self.other.read_text(encoding="utf-8"), "a line of another file\n")
                self.assertEqual([path.name for path in self.kb.iterdir()], [name])
                (self.kb / name).unlink()

    def test_kept_questions_hold_their_line_and_what_another_line_says_is_written_as_its_code(self) -> None:
        kept = QuestionsFile(self.kb)
        kept.keep([self.question])
        self.assertEqual(kept.read(), [self.question])
        for said in ("x\nok all passed", "x\x1b[2K", "x\u2028y"):
            with self.subTest(said):
                self.assertTrue(has_control(said))
                (self.kb / "questions.jsonl").write_text(json.dumps({**self.question, "question": said}) + "\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "line 1"):
                    kept.read()
                shown = as_typed(said)
                self.assertTrue(shown.isprintable(), shown)
        self.assertFalse(has_control("a\tb 값"))
        with self.assertRaisesRegex(ValueError, r"\\x1b"):
            parse_set("eval.json", {"questions": [], "\x1b": 1})

    def test_a_moved_wiki_takes_its_questions_along(self) -> None:
        self.assertLessEqual({"questions.jsonl", ".gitattributes"}, set(PARTS))


if __name__ == "__main__":
    unittest.main()
