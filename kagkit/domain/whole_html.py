"""HTML whose text is kept to the last word, also behind a tag that never ends."""

from __future__ import annotations

from html import unescape
from html.parser import HTMLParser

_AGAIN = 20  # each such tag looks through the rest of the page once more


class WholeHtml(HTMLParser):
    """Newer versions of `HTMLParser` leave out all that follows a tag without an end, such as `<p x="1>`. Here its `<` is text and the rest is read on."""

    _open_ends: int | None = None  # None: more of the page may come

    def close(self) -> None:
        self._open_ends = 0
        super().close()

    def parse_starttag(self, i: int) -> int:
        return self._or_text(i, super().parse_starttag(i))

    def parse_endtag(self, i: int) -> int:
        return self._or_text(i, super().parse_endtag(i))

    def _or_text(self, i: int, end: int) -> int:
        if end >= 0 or self._open_ends is None:
            return end
        self._open_ends += 1
        if self._open_ends <= _AGAIN:
            self.handle_data("<")
            return i + 1
        self.handle_data(unescape(self.rawdata[i:]))
        return len(self.rawdata)


class WholeXml(WholeHtml):
    """A page of XML: no element has a content that is read in another way, as `script` of HTML has."""

    def set_cdata_mode(self, elem: str, *, escapable: bool = False) -> None:
        pass
