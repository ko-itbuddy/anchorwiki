"""The summary of a function or class that a tool writes: what it is, where it is, and what the comment above it says.

`function save in src/a.ts /** Stores the cart */`: the comment signs say whose words these are. No word is added to
them, because every word of a summary is searched.
"""

from __future__ import annotations

import re
import textwrap
from collections.abc import Iterable
from html.parser import HTMLParser

from kagkit.domain.redaction import holds_value

MOST_LETTERS = 300
MORE = " …"  # ends a comment that was longer
MOST_ALIKE = 8  # the same words above more definitions of one source tell none of them apart

_OPEN, _CLOSE = " /** ", " */"
_FRAME = re.compile(r"^\s*/\*\*?|\*+/\s*$")
_STAR = re.compile(r"^\s*\*? ?")
_SAYS = re.compile(r"^\s*@(?:description|desc|summary|brief)\b[ :]*", re.IGNORECASE)
_TAG = re.compile(r"^\s*(?:@\w|[:\\]\w+[^:]*:(?:\s|$))")
_SECTION = re.compile(
    r"^\s*(?:Args|Arguments|Parameters|Params|Returns?|Raises|Throws|Yields|Examples?|Attributes|See Also)\s*:?\s*$",
    re.IGNORECASE)
_INLINE = re.compile(r"\{@\w+\s*([^{}]*)\}")
_NO_DESCRIPTION = re.compile(
    r"copyright|all rights reserved|SPDX-|licen[sc]ed under|@licen[sc]e|@fileoverview|@overview\b|@file\b"
    r"|eslint-|@ts-|prettier-ignore|istanbul ignore|c8 ignore",
    re.IGNORECASE)


class _Words(HTMLParser):
    """The text of a comment without its markup."""

    def __init__(self) -> None:
        super().__init__()
        self.said: list[str] = []

    def handle_data(self, data: str) -> None:
        self.said.append(data)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.said.append(" ")

    def handle_endtag(self, tag: str) -> None:
        self.said.append(" ")


def _without_markup(text: str) -> str:
    words = _Words()
    words.feed(text)
    words.close()
    return "".join(words.said)


def described(raw: str) -> str:
    """What a doc comment says about the definition below it, on one line; empty when it says nothing of it."""
    if _NO_DESCRIPTION.search(raw):
        return ""
    said: list[str] = []
    for line in _FRAME.sub("", raw).splitlines():
        line = _SAYS.sub("", _STAR.sub("", line, count=1))
        if _TAG.match(line) or _SECTION.match(line):
            break
        said.append(line)
    words = _without_markup(_INLINE.sub(r"\1", " ".join(said))).replace("/*", " ").replace("*/", " ")
    words = " ".join(words.split())
    return words if re.search(r"[^\W\d_]", words) else ""


def joined(parts: Iterable[str]) -> str:
    """Several descriptions of one definition as one, each thing said once; empty when one holds a value like a key."""
    kept: list[str] = []
    for part in filter(None, parts):
        if not any(part.rstrip(". ") in other for other in kept):
            kept = [other for other in kept if other.rstrip(". ") not in part] + [part]
    words = " ".join(p if p.endswith((".", "!", "?")) or p is kept[-1] else f"{p}." for p in kept)
    return "" if holds_value(words) else textwrap.shorten(words, MOST_LETTERS, placeholder=MORE)


def plain_summary(kind: str, qualname: str, path: str) -> str:
    return f"{kind} {qualname} in {path}"


def with_comment(summary: str, comment: str) -> str:
    return f"{summary}{_OPEN}{comment}{_CLOSE}" if comment else summary


def comment_behind(plain: str, summary: str) -> str | None:
    """The comment in a summary that a tool wrote; None when these are the words of somebody else."""
    if summary == plain:
        return ""
    if summary.startswith(plain + _OPEN) and summary.endswith(_CLOSE):
        return summary[len(plain + _OPEN):-len(_CLOSE)]
    return None
