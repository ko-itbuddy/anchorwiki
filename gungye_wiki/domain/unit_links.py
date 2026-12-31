"""What a service says that a ticket, a page or a screen is linked with, and the relation that each link is.

A snapshot keeps each link on a line of its header, `link_<n>: {...}`, which only the program writes: nothing in the
text of a ticket or a page can pass for one.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, fields
from typing import Any
from urllib.parse import urlsplit

from gungye_wiki.domain.signs import is_ticket_key

# The words of a kind of link for its two ends -> the relation. Any other pair keeps its own words.
_RELATION = {
    ("blocks", "is blocked by"): "blocks",
    ("duplicates", "is duplicated by"): "duplicates",
    ("causes", "is caused by"): "causes",
    ("relates to", "relates to"): "relates_to",
}
OWN_WORDS, PART, NAMES, LEADS = "links_to", "contains", "references", "navigates_to"
TICKET, PAGE, SCREEN = "ticket", "page", "screen"



@dataclass(frozen=True)
class UnitLink:
    rel: str
    outward: bool  # the unit of the snapshot is the source of the relation
    other: str  # key of the other ticket, number of the other page ("" when only its title is said), or file and node of the screen
    words: str = ""  # of a relation that keeps the words of the service: for the source, then for the destination
    back: str = ""
    kind: str = TICKET  # of the other end
    url: str = ""  # where the other one stands, when the service says it
    title: str = ""  # of the other page
    space: str = ""  # of a page that is named by its title
    by: str = ""  # what a person clicks on

    def said(self, mine: str) -> str:
        """The sentence of the service, from the source: it reads the same from both ends."""
        a, b = (mine, self.other) if self.outward else (self.other, mine)
        return f"{a} {self.words} {b}" if self.words else ""


def link_of(kind: Mapping[str, Any], outward: bool, other: str) -> UnitLink | None:
    """One entry of `issuelinks`: the kind of link, and whether the other ticket is its `outwardIssue`."""
    key = other.strip().upper()
    if not is_ticket_key(key):
        return None
    words, back = (" ".join(str(kind.get(name) or "").split()) for name in ("outward", "inward"))
    if rel := _RELATION.get((words.lower(), back.lower())):
        return UnitLink(rel, outward, key)
    name = " ".join(str(kind.get("name") or "").split())
    return UnitLink(OWN_WORDS, outward, key, words or name or back, back or name or words)


def part_of(other: str, parent: bool) -> UnitLink | None:
    """The parent or a subtask: the parent contains."""
    key = other.strip().upper()
    return UnitLink(PART, not parent, key) if is_ticket_key(key) else None


def ticket_at(key: str, url: str = "") -> UnitLink | None:
    """A ticket that a page names by a macro (without an address) or by its address."""
    key = key.strip().upper()
    return UnitLink(OWN_WORDS, True, key, url=url) if is_ticket_key(key) else None


def page_at(number: str = "", *, title: str = "", space: str = "", url: str = "", parent: bool = False) -> UnitLink | None:
    """A page that a page names by its number, or by its title and space; or the parent, which contains it."""
    link = UnitLink(PART if parent else NAMES, not parent, number.strip(), kind=PAGE, url=url, title=" ".join(title.split()), space=space.strip())
    return link if _holds(link) else None


def screen_at(file: str, node: str, by: str = "") -> UnitLink | None:
    """The screen that a click leads to."""
    link = UnitLink(LEADS, True, f"{file}/{node}", kind=SCREEN, by=" ".join(by.split()))
    return link if _holds(link) else None


def _is_view(text: str) -> bool:
    file, _, node = text.partition("/")
    return bool(file and node) and "/" not in node and not any(c.isspace() for c in text)


def _holds(link: UnitLink) -> bool:
    if link.kind == PAGE:
        return link.other.isdecimal() or not link.other and bool(link.title)
    return bool({TICKET: is_ticket_key, SCREEN: _is_view}[link.kind](link.other)) if link.kind in (TICKET, SCREEN) else False


def host_of(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").rstrip(".")
    except ValueError:
        return ""


def header_line(number: int, link: UnitLink) -> str:
    told = {f.name: getattr(link, f.name) for f in fields(link)}
    return f"link_{number}: " + json.dumps({k: v for k, v in told.items() if v != "" and (k, v) != ("kind", TICKET)}, ensure_ascii=False)


def of_header(value: str) -> UnitLink | None:
    try:
        told = json.loads(value)
        more = {f.name: str(told[f.name]) for f in fields(UnitLink)[3:] if f.name in told}
        link = UnitLink(str(told["rel"]), bool(told["outward"]), str(told.get("other", "")), **more)
    except (ValueError, KeyError, TypeError):
        return None
    return link if _holds(link) else None


def links_by_line(snapshot: str) -> tuple[tuple[int, UnitLink], ...]:
    """(line number, link) of the header of a snapshot: the lines below its title, as far as the first empty one."""
    found = []
    for number, line in enumerate(snapshot.split("\n")[1:], 2):
        if not line.strip():
            break
        name, _, value = line.partition(":")
        if name.startswith("link_") and (link := of_header(value.strip())):
            found.append((number, link))
    return tuple(found)
