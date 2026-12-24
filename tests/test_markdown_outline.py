"""What is decided from the grammar of Markdown: the heading of a passage, and that no line of a document is lost."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.markdown_outline import read_outline  # noqa: E402
from kagkit.adapters import markdown_outline  # noqa: E402
from kagkit.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from kagkit.adapters.vcs.source_files import sha256_text  # noqa: E402
from kagkit.domain.chunking import chunk_list_lines, chunk_markdown_sections  # noqa: E402
from kagkit.domain.markdown import outline_of  # noqa: E402
from kagkit.domain.model import Anchor, DriftStatus, Locator, Source  # noqa: E402

CASES = {  # what a document holds -> (section, text) of each passage
    "a comment in code": ("# A\n```sh\n# comment\nrun\n```\nafter\n", [("A", "```sh\n# comment\nrun\n```\nafter")]),
    "an empty line in code": ("# A\n~~~\n## x\n\n## y\n~~~\n", [("A", "~~~\n## x"), ("A", "## y\n~~~")]),
    "code with fences in it": ("# A\n````\n```\n# x\n````\n# B\nb\n", [("A", "````\n```\n# x\n````"), ("B", "b")]),
    "code that never ends": ("# A\n```\n# x\n", [("A", "```\n# x")]),
    "underlined headings": ("Setext\n===\na\n\nSub\n---\nb\n", [("Setext", "a"), ("Setext > Sub", "b")]),
    "an underlined heading of two lines": ("One\ntwo\n---\na\n", [("One two", "a")]),
    "marks at the end": ("## A ##\na\n", [("A", "a")]),
    "marks in the title": ("# **A** `b` #1\na\n", [("**A** `b` #1", "a")]),
    "no heading without a space or a title": ("#a\n\n#\nb\n", [("root", "#a"), ("root", "#\nb")]),
    "a rule": ("a\n\n---\nb\n", [("root", "a"), ("root", "---\nb")]),
    "a table": ("# A\n| a | b |\n|---|---|\n| # c | d |\n# B\nb\n", [("A", "| a | b |\n|---|---|\n| # c | d |"), ("B", "b")]),
    "a table without outer lines": ("a | b\n--|--\nc | d\n", [("root", "a | b\n--|--\nc | d")]),
    "headings in a quote or a list": ("# A\n> # q\n\n- # i\n", [("A", "> # q"), ("A", "- # i")]),
    "a comment of HTML": ("# A\n<!--\n# x\n-->\na\n", [("A", "<!--\n# x\n-->\na")]),
    "fields at the start": ("---\n# note\ntitle: x\n---\n# A\na\n", [("root", "---\n# note\ntitle: x\n---"), ("A", "a")]),
    "a rule at the start": ("---\n# A\na\n\n---\nb\n", [("root", "---"), ("A", "a"), ("A", "---\nb")]),
    "line ends of Windows": ("# A\r\n```\r\n# x\r\n```\r\n", [("A", "```\n# x\n```")]),
    "a lone carriage return": ("a\rb\n\n# A\nc\n", [("root", "a\rb"), ("A", "c")]),
    "a mark at the start": ("\ufeff# A\na\n", [("A", "a")]),
    "nothing": ("", []),
}
LISTS = {  # -> the text of each block
    "code": ("- one\n```\n- no item\n# no heading\n\n- none either\n```\n- two\n",
             ["- one\n```\n- no item\n# no heading\n\n- none either\n```", "- two"]),
    "a number that starts no list": ("chapters\n2. is the best\n", ["chapters\n2. is the best"]),
    "lists in items": ("- a\n  - b\n    1. c\n- d\n", ["- a\n  - b\n    1. c", "- d"]),
    "an underlined heading": ("Day\n===\n- a\n- b\n", ["- a", "- b"]),
}


class TestTheCutting(unittest.TestCase):
    def test_sections(self) -> None:
        for name, (text, expected) in CASES.items():
            with self.subTest(name):
                self.assertEqual([(c.locator["section"], c.text) for c in chunk_markdown_sections("s", "d.md", text)], expected)

    def test_lists(self) -> None:
        for name, (text, expected) in LISTS.items():
            with self.subTest(name):
                self.assertEqual([c.text for c in chunk_list_lines("s", "d.md", text)], expected)

    def test_each_line_stands_in_one_passage(self) -> None:
        texts = [case[0] for case in (*CASES.values(), *LISTS.values())]
        texts += [p.read_text(encoding="utf-8") for p in sorted((ROOT / "docs").rglob("*.md"))]
        self.assertGreater(len(texts), len(CASES) + len(LISTS))
        for text in texts:
            text = text.removeprefix("\ufeff").replace("\r\n", "\n")
            of_headings = {n for first, h in outline_of(text).headings.items() for n in range(first, h.last + 1)}
            lines = [line.strip() for n, line in enumerate(text.split("\n"), start=1) if line.strip() and n not in of_headings]
            for cut in (chunk_markdown_sections, chunk_list_lines):
                with self.subTest(cut.__name__, text=text[:40]):
                    found = [line.strip() for c in cut("s", "d.md", text) for line in c.text.split("\n") if line.strip()]
                    self.assertEqual(found, lines)

    def test_a_megabyte_in_two_seconds(self) -> None:
        part = "".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "docs").rglob("*.md")))
        text = part * (1_000_000 // len(part.encode()) + 1)
        start = time.process_time()  # of this process: the computer may be busy with others
        self.assertTrue(chunk_markdown_sections("s", "d.md", text))
        self.assertLess(time.process_time() - start, 2)


class TestRecordedPlaces(unittest.TestCase):
    """Places as they were recorded when each line with a # counted as a heading."""

    TEXT = "# Guide\n\n```sh\n# start\nrun\n```\n\nfee is 3\n\n## Rules ##\n\nsame\n\n```\n# x\n```\n\nsame\n"

    def drift(self, section: str, paragraph: int, words: str, text: str = TEXT) -> tuple[DriftStatus, object]:
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "g.md").write_text(text, encoding="utf-8")
            place = Locator("doc", {"doc_id": "g.md", "section": section, "paragraph": paragraph})
            found = DocEvidenceAdapter().is_current(Source("s", "doc", folder), place, Anchor("doc", {"sha256": sha256_text(words)}))
        where = found.new_locator.data if found.new_locator else {}
        return found.status, (where.get("section"), where.get("paragraph"))

    def test_the_same_passage_is_found_below_its_real_heading(self) -> None:
        self.assertEqual(self.drift("start", 2, "fee is 3"), (DriftStatus.MOVED, ("Guide", 2)))
        self.assertEqual(self.drift("start > Rules ##", 1, "same"), (DriftStatus.MOVED, ("Guide > Rules", 1)))
        self.assertEqual(self.drift("x", 2, "same"), (DriftStatus.MOVED, ("Guide > Rules", 3)))  # the second of two

    def test_all_else_is_changed(self) -> None:
        changed = (DriftStatus.CHANGED, (None, None))
        self.assertEqual(self.drift("start", 1, "run\n```"), changed)  # it was half a block of code
        self.assertEqual(self.drift("start", 2, "fee is 4"), changed)
        self.assertEqual(self.drift("Other", 2, "fee is 3"), changed)  # that was never its heading
        self.assertEqual(self.drift("start", 2, "fee is 3", self.TEXT.replace("# start\n", "")), changed)


class TestWithoutTheParser(unittest.TestCase):
    def test_the_command_ends_and_says_what_to_install(self) -> None:
        markdown_outline._parser.cache_clear()
        self.addCleanup(markdown_outline._parser.cache_clear)
        with mock.patch.dict(sys.modules, {"markdown_it": None}), self.assertRaises(SystemExit) as ended:
            chunk_markdown_sections("s", "d.md", "a")
        self.assertRegex(str(ended.exception), "markdown-it-py.*install parsers --yes")

    def test_the_program_says_its_version(self) -> None:
        code = "import runpy, sys; sys.modules['markdown_it'] = None; sys.argv = ['anc', '--version']; runpy.run_path(sys.path[0] + '/scripts/anc.py', run_name='__main__')"
        done = subprocess.run([sys.executable, "-c", f"import sys; sys.path[0] = {str(ROOT)!r}; {code}"], capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("AnchorWiki", done.stdout)



class HeadingBelowATagTest(unittest.TestCase):
    """Instruction files for AI programs put a heading right below a line that holds only a tag."""

    def titles(self, text: str) -> list[str]:
        return [h.title for h in read_outline(text).headings.values()]

    def test_it_is_a_heading(self) -> None:
        for text, titles in (
            ("# Shop\n\n<orders>\n## Orders\n\nfirst rule\n</orders>\n## Next\n", ["Shop", "Orders", "Next"]),
            ("<div>\ntext\n## In\nmore\n</div>\n### After\n", ["In", "After"]),
            ("<presto>\n## Yes\n", ["Yes"]),
        ):
            with self.subTest(text):
                self.assertEqual(self.titles(text), titles)

    def test_what_is_no_text_stays_none(self) -> None:
        for text in ("<!-- a\n\n## no\n-->\n", "<pre>\n## no\n</pre>\n", "<script>\n# no\n\n# no\n</script>\n", "<rules>\n```\n# no\n```\n</rules>\n",
                     "<a>\n#tag\n", "- <x>\n  ## in an item\n"):
            with self.subTest(text):
                self.assertEqual(self.titles(text), [])


if __name__ == "__main__":
    unittest.main()
