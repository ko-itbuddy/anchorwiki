"""The summary of a function or class that a tool writes: what it is, where it is, and what the comment above it says.

`function save in src/a.ts /** Stores the cart */`: the comment signs say whose words these are. No word is added to
them, because every word of a summary is searched.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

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
_MARKUP = re.compile(r"</?[A-Za-z][^<>]*>")
_NO_DESCRIPTION = re.compile(
    r"copyright|all rights reserved|SPDX-|licen[sc]ed under|@licen[sc]e|@fileoverview|@overview\b|@file\b"
    r"|eslint-|@ts-|prettier-ignore|istanbul ignore|c8 ignore",
    re.IGNORECASE)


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
    words = _MARKUP.sub(" ", _INLINE.sub(r"\1", " ".join(said))).replace("/*", " ").replace("*/", " ")
    words = " ".join(words.split())
    return words if re.search(r"[^\W\d_]", words) else ""


def joined(parts: Iterable[str]) -> str:
    """Several descriptions of one definition as one, each thing said once; empty when one holds a value like a key."""
    kept: list[str] = []
    for part in filter(None, parts):
        if not any(part.rstrip(". ") in other for other in kept):
            kept = [other for other in kept if other.rstrip(". ") not in part] + [part]
    words = " ".join(p if p.endswith((".", "!", "?")) or p is kept[-1] else f"{p}." for p in kept)
    if holds_value(words):
        return ""
    if len(words) <= MOST_LETTERS:
        return words
    cut = words[:MOST_LETTERS + 1]
    return (cut.rpartition(" ")[0] or cut[:MOST_LETTERS]).rstrip() + MORE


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
