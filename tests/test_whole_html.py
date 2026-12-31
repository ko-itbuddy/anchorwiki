"""A page is read to its last word, whichever version of Python reads it."""

from __future__ import annotations

import unittest

import tests  # noqa: F401 - settings of its own
from gungye_wiki.domain.whole_html import WholeHtml, WholeXml


class _Words(WholeHtml):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[str] = []
        self.said: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag)

    def handle_data(self, data: str) -> None:
        self.said.append(data)


class _XmlWords(_Words, WholeXml):
    pass


def read(page: str, parser: type[_Words] = _Words) -> tuple[list[str], str]:
    words = parser()
    words.feed(page)
    words.close()
    return words.tags, "".join(words.said)


class WholeHtmlTest(unittest.TestCase):
    def test_nothing_after_a_tag_without_an_end_is_lost(self) -> None:
        for page, tags, said in (
            ('<p x="1>a</p><p>b</p>', ["p"], '<p x="1>ab'), ("<b>k</b><i", ["b"], "k<i"), ("a < b", [], "a < b"), ("x</", [], "x</"),
            ('<p x="1">a</p>', ["p"], "a"), ("", [], ""),
        ):
            with self.subTest(page=page):
                self.assertEqual(read(page), (tags, said))

    def test_xml_has_no_element_whose_content_is_read_in_another_way(self) -> None:
        for name in ("script", "style", "title", "textarea", "xmp", "iframe", "plaintext"):
            with self.subTest(name=name):
                self.assertEqual(read(f"<{name}><b>x</b></{name}>", _XmlWords), ([name, "b"], "x"))

    def test_tags_that_never_close_stay_text(self) -> None:
        page = '<p x="' * 2
        self.assertEqual(read(page), ([], page))


if __name__ == "__main__":
    unittest.main()
