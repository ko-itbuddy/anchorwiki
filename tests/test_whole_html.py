"""A page is read to its last word, whichever version of Python reads it."""

from __future__ import annotations

import time
import unittest

import tests  # noqa: F401 - settings of its own
from kagkit.domain.whole_html import WholeHtml
from tests.effort import must_end  # noqa: E402


class _Words(WholeHtml):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[str] = []
        self.said: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag)

    def handle_data(self, data: str) -> None:
        self.said.append(data)


def read(page: str) -> tuple[list[str], str]:
    words = _Words()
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

    def test_a_long_page_of_such_tags_ends_and_is_whole(self) -> None:
        page = '<p x="' * 500_000
        with must_end("a page of tags that never close"):
            self.assertEqual(read(page), ([], page))


if __name__ == "__main__":
    unittest.main()
