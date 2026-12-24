"""Outside values that Python's own library reads: entities of a page, the host of an address."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.domain.confluence_md import confluence_storage_to_markdown  # noqa: E402


def _text(xhtml: str) -> str:
    return confluence_storage_to_markdown(xhtml)[0].strip()


class TestEntitiesOfAPage(unittest.TestCase):
    def test_every_name_of_html_is_read(self) -> None:
        self.assertEqual(_text("<p>&Zcaron; &frac12; x&sup2; &alpha;</p>"), "\u017d \u00bd x\u00b2 \u03b1")

    def test_a_space_that_does_not_break_is_a_plain_space(self) -> None:
        self.assertEqual(_text("<p>a&nbsp;b&#160;c&#xA0;d&NonBreakingSpace;e\u00a0f</p>"), "a b c d e f")

    def test_only_a_whole_name_with_its_semicolon_is_read(self) -> None:
        for as_written in ("see ?a=1&copy=2", "a &copy b", "&notit; and &copyx;", "&nosuchname;"):
            self.assertEqual(_text(f"<p>{as_written}</p>"), as_written)

    def test_each_entity_is_read_once(self) -> None:
        self.assertEqual(_text("<p>&amp;lt; &amp;frac12; &amp;#65;</p>"), "&lt; &frac12; &#65;")

    def test_a_number_means_the_character_of_that_number(self) -> None:
        self.assertEqual(_text("<p>&#65;&#x41;&#8364;</p>"), "AA\u20ac")
        self.assertEqual(_text("<p>a&#128;b&#1;c</p>"), "a\x80b\x01c")
        self.assertEqual(_text("<p>&#0; &#xD800; &#1114112;</p>"), "&#0; &#xD800; &#1114112;")


if __name__ == "__main__":
    unittest.main()
