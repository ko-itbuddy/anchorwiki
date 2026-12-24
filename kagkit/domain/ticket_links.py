"""What a ticket service says that a ticket is linked with, and the relation that each link is.

A snapshot keeps each link on a line of its header, `link_<n>: {...}`, which only the program writes: nothing in the
text of a ticket can pass for one.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

# The words of a kind of link for its two ends -> the relation. Any other pair keeps its own words.
_RELATION = {
    ("blocks", "is blocked by"): "blocks",
    ("duplicates", "is duplicated by"): "duplicates",
    ("causes", "is caused by"): "causes",
    ("relates to", "relates to"): "relates_to",
}
OWN_WORDS, PART = "links_to", "contains"
_KEY = re.compile(r"[A-Z][A-Z0-9_]*-\d+")


@dataclass(frozen=True)
class TicketLink:
    rel: str
    outward: bool  # the ticket of the snapshot is the source of the relation
    other: str  # key of the other ticket
    words: str = ""  # of a relation that keeps the words of the service: for the source, then for the destination
    back: str = ""

    def said(self, mine: str) -> str:
        """The sentence of the service, from the source: it reads the same from both ends."""
        a, b = (mine, self.other) if self.outward else (self.other, mine)
        return f"{a} {self.words} {b}" if self.words else ""


def link_of(kind: Mapping[str, Any], outward: bool, other: str) -> TicketLink | None:
    """One entry of `issuelinks`: the kind of link, and whether the other ticket is its `outwardIssue`."""
    key = other.strip().upper()
    if not _KEY.fullmatch(key):
        return None
    words, back = (" ".join(str(kind.get(name) or "").split()) for name in ("outward", "inward"))
    if rel := _RELATION.get((words.lower(), back.lower())):
        return TicketLink(rel, outward, key)
    name = " ".join(str(kind.get("name") or "").split())
    return TicketLink(OWN_WORDS, outward, key, words or name or back, back or name or words)


def part_of(other: str, parent: bool) -> TicketLink | None:
    """The parent or a subtask: the parent contains."""
    key = other.strip().upper()
    return TicketLink(PART, not parent, key) if _KEY.fullmatch(key) else None


def header_line(number: int, link: TicketLink) -> str:
    told = {"rel": link.rel, "outward": link.outward, "other": link.other, "words": link.words, "back": link.back}
    return f"link_{number}: " + json.dumps({k: v for k, v in told.items() if v != ""}, ensure_ascii=False)


def of_header(value: str) -> TicketLink | None:
    try:
        told = json.loads(value)
        link = TicketLink(str(told["rel"]), bool(told["outward"]), str(told["other"]), str(told.get("words", "")), str(told.get("back", "")))
    except (ValueError, KeyError, TypeError):
        return None
    return link if _KEY.fullmatch(link.other) else None


def links_by_line(snapshot: str) -> tuple[tuple[int, TicketLink], ...]:
    """(line number, link) of the header of a snapshot: the lines below its title, as far as the first empty one."""
    found = []
    for number, line in enumerate(snapshot.split("\n")[1:], 2):
        if not line.strip():
            break
        name, _, value = line.partition(":")
        if name.startswith("link_") and (link := of_header(value.strip())):
            found.append((number, link))
    return tuple(found)
