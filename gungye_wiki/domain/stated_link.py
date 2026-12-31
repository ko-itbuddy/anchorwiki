"""The link that a document gives for what stands under a heading: `원본: https://...`.

Only what the document says. Nobody has checked that the address leads to the original, so it is
never put where a checked origin stands.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from gungye_wiki.domain.markdown import outline_of
from gungye_wiki.domain.redaction import find_values

LABELS = ("원본", "출처", "링크", "source", "original", "link")
_LINE = re.compile(rf"\s*(?:[-*+>]\s+)*(?:\*\*|__)?(?:{'|'.join(LABELS)})(?:\*\*|__)?\s*[:：](?:\*\*|__)?\s*(?P<rest>.+)", re.IGNORECASE)
_START = re.compile(r"https?://", re.IGNORECASE)
# What may stand in an address here. Everything that could end a link or a cell of a table is left out.
_ADDRESS = re.compile(r"https?://(?P<host>[A-Za-z0-9.-]+(?::\d{1,5})?)(?:[/?#][^\s<>\[\]()|\"'`\\]*)?", re.IGNORECASE)


def _ends_there(rest: str) -> bool:
    return not rest or rest[0].isspace() or rest[0] in ">)],;"


def _addresses(text: str) -> list[str]:
    """Each address of a line, "" for one that cannot be shown: a login, a key, or a sign that breaks a table."""
    found = []
    for start in _START.finditer(text):
        whole = _ADDRESS.match(text, start.start())
        address = whole[0].rstrip(".,;") if whole else ""
        fits = whole and _ends_there(text[whole.end():]) and any(c.isalnum() for c in whole["host"]) and "@" not in address
        found.append(address if fits and not find_values(address) else "")
    return found


def link_of(paragraphs: Iterable[tuple[int, str]]) -> str:
    """The one address that the paragraphs of a heading name, else "". Each comes with its number under the heading.

    Two headings of one name in a document cannot be told apart, and then a number comes twice.
    """
    ordered: Sequence[tuple[int, str]] = sorted(paragraphs)
    if len({number for number, _ in ordered}) < len(ordered):
        return ""
    found: set[str] = set()
    text = "\n\n".join(text for _, text in ordered)  # code may hold an empty line, and is cut there
    if not _START.search(text):
        return ""
    fenced = outline_of(text).fenced
    for number, line in enumerate(text.split("\n"), start=1):
        if number not in fenced and (said := _LINE.fullmatch(line)):
            found.update(_addresses(said["rest"]))
    return found.pop() if len(found) == 1 else ""
