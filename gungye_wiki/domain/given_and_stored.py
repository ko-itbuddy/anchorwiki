"""Compares what a service gave with what was stored, text by text.

It finds the texts of an answer in its own way and shares no code with the converters: a fault there must not
hide itself here.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from gungye_wiki.domain.whole_html import WholeXml

_SHOWN_PARAMETERS = frozenset({"title", "key"})
_FORM_ONLY = frozenset({"ac:task-id", "ac:task-uuid", "ac:task-status", "ac:adf-attribute", "ac:adf-fallback"})
_IN_ATTRIBUTES = frozenset({
    "ri:content-title", "ri:filename", "ri:parameter", "ri:content-id", "ri:posting-day", "ri:value", "ri:key", "ri:space-key", "datetime", "ac:emoji-fallback", "ac:alt", "ac:title",
})
_ADF_TEXTS = ("text", "title", "url", "alt", "language")
_AMPERSAND = "\x01"  # stands for `&` while the parser reads: it would read entities as HTML does, not as XML. XML has no such character
Given = tuple[str, str, bool]  # the text, what kind of place it stood in, and whether the page hides it


@dataclass(frozen=True)
class Comparison:
    given: int
    stored: int
    left_out: int  # not stored, and said so
    missing: tuple[tuple[str, str], ...]  # text and kind: not stored, and nobody said so

    @property
    def ok(self) -> bool:
        return not self.missing

    def kinds(self) -> Counter[str]:
        return Counter(kind for _, kind in self.missing)


def bare(text: str) -> str:
    """Without what only gives a text its form: spaces, escapes and the marks of struck text."""
    return "".join(text.replace("~~", "").replace("\\", "").split())


def _opened(value: Any) -> Iterator[str]:
    """The addresses that the actions of a click open, also those under a condition."""
    if isinstance(value, dict):
        if value.get("type") == "URL":
            yield str(value.get("url") or "")
        value = list(value.values())
    for one in value if isinstance(value, list) else ():
        yield from _opened(one)


def figma_texts(node: dict[str, Any], hidden: bool = False) -> Iterator[Given]:
    """Every text of a layer and of those below it, and whether it is hidden on the screen."""
    hidden = hidden or node.get("visible") is False
    if node.get("characters"):
        yield str(node["characters"]), str(node.get("type") or "?"), hidden
    for style in (node.get("style") or {}, *(node.get("styleOverrideTable") or {}).values()):
        yield str((style.get("hyperlink") or {}).get("url") or ""), "link", hidden
    yield from ((address, "link", hidden) for address in _opened(node.get("interactions")))
    for note in node.get("annotations") or []:
        yield str(note.get("label") or note.get("labelMarkdown") or ""), "annotation", hidden
    yield str((node.get("devStatus") or {}).get("description") or ""), "description", hidden
    for child in node.get("children") or []:
        yield from figma_texts(child, hidden)


def adf_texts(node: Any) -> Iterator[Given]:
    if isinstance(node, list):
        for one in node:
            yield from adf_texts(one)
    if not isinstance(node, dict):
        return
    if node.get("type") == "text":
        yield str(node.get("text") or ""), "text", False
    for mark in node.get("marks") or []:
        if mark.get("type") == "link":
            for name in ("href", "title"):
                yield str((mark.get("attrs") or {}).get(name) or ""), "link", False
    attrs = node.get("attrs") or {}
    if node.get("type") in ("inlineCard", "blockCard", "embedCard"):
        yield from ((str((attrs.get("data") or {}).get(name) or ""), str(node["type"]), False) for name in ("url", "name"))
    if node.get("type") == "date" and str(attrs.get("timestamp") or "").lstrip("-").isdigit():
        yield str((datetime(1970, 1, 1) + timedelta(milliseconds=int(attrs["timestamp"]))).date()), "date", False
    names = [name for name in _ADF_TEXTS if attrs.get(name)] or (["shortName"] if attrs.get("shortName") else [])
    for name in names:
        yield str(attrs[name]), str(node.get("type") or "?"), False
    yield from adf_texts(node.get("content"))


_Event = tuple[str, str, dict[str, str]]  # start, empty (a tag that ends itself), end, data or mark; tag or data; attributes


class _Events(WholeXml):
    """What `html.parser` finds, one after the other."""

    def __init__(self) -> None:
        super().__init__()
        self.found: list[_Event] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.found.append(("start", tag, {name: value or "" for name, value in attrs}))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.found.append(("empty", tag, {name: value or "" for name, value in attrs}))

    def handle_endtag(self, tag: str) -> None:
        self.found.append(("end", tag, {}))

    def handle_data(self, data: str) -> None:
        self.found.append(("data", data, {}))

    def handle_pi(self, data: str) -> None:
        self.found.append(("mark", "", {}))

    handle_decl = unknown_decl = handle_comment = handle_pi  # type: ignore[assignment]


def _sections(xhtml: str) -> tuple[list[str], str]:
    """The content of each CDATA section, and the markup without them and without comments."""
    code: list[str] = []
    kept: list[str] = []
    ends = {"<!--": "-->", "<![CDATA[": "]]>"}
    done, at = 0, xhtml.find("<!")
    while at >= 0:
        opening = next((sign for sign in ends if xhtml.startswith(sign, at)), "")
        end = xhtml.find(ends[opening], at + len(opening)) if opening else -1
        if end >= 0:
            kept.append(xhtml[done:at])
            if opening == "<![CDATA[":
                code.append(xhtml[at + len(opening):end])
                kept.append("<x/>")
            done = end + len(ends[opening])
        elif opening:
            del ends[opening]  # none is closed from here on
        at = xhtml.find("<!", max(done, at + 2))
    return code, "".join((*kept, xhtml[done:]))


def _events(markup: str) -> list[_Event]:
    """Each piece from one `<` to the next is read alone: a quote that is never closed spoils one tag, not the page."""
    reader = _Events()
    first, *others = markup.replace("&", _AMPERSAND).split("<")
    for piece in (first, *(f"<{other}" for other in others)):
        if piece.startswith("<!") and ">" not in piece:  # a declaration or a comment that does not end
            reader.handle_pi("")
            continue
        reader.feed(piece)
        reader.close()
        reader.reset()
    return reader.found


def _divided(text: str) -> Iterator[str]:
    """An entity divides a text: the letters on both sides are compared, the sign itself is not."""
    first, *others = text.split(_AMPERSAND)
    part = [first]
    for other in others:
        name, end, after = other.partition(";")
        if end and name.removeprefix("#").replace("_", "a").isalnum():
            yield "".join(part)
            part = [after]
        else:
            part += ("&", other)
    yield "".join(part)


def storage_texts(xhtml: str) -> Iterator[Given]:
    code, markup = _sections(xhtml)
    for source in code:
        for line in source.splitlines():
            yield line, "code", False
    events = _events(markup)
    ends: defaultdict[str, list[int]] = defaultdict(list)
    for at, (what, name, _) in enumerate(events):
        if what == "end":
            ends[name].append(at)
    with_adf = any(what in ("start", "empty") and name == "ac:adf-content" for what, name, _ in events)

    def closed_at(tag: str, at: int) -> int:
        """Where the element that begins at `at` ends, 0 when it never does."""
        found = bisect_right(ends[tag], at)
        return ends[tag][found] if found < len(ends[tag]) else 0

    hidden: list[str] = []
    parameters: list[str] = []
    attributes: list[tuple[str, str]] = []
    texts: list[str] = []
    text: list[str] = []  # comments do not divide it, tags do
    image = False  # an attached image is counted as a picture, not as a text
    at = 0
    while at < len(events):
        what, name, attrs = events[at]
        if what == "data":
            text.append(name)
            image = image and not name.strip()  # only an attachment right inside of an image
            at += 1
            continue
        texts.append("".join(text))
        text = []
        attached, image = image and name == "ri:attachment", what == "start" and name == "ac:image"
        if what == "start" and (end := closed_at(name, at)):
            inside = [data for kind, data, _ in events[at + 1:end] if kind == "data"]
            if name == "ac:placeholder":
                hidden.append(" ".join(" ".join(inside).split()).replace(_AMPERSAND, "&"))
                at = end + 1
                continue
            if name == "ac:parameter" and "ac:name" in attrs:
                if attrs["ac:name"].lower() in _SHOWN_PARAMETERS:
                    parameters += inside
                at = end + 1
                continue
            if name in _FORM_ONLY and (with_adf or name != "ac:adf-fallback"):
                at = end + 1
                continue
        if not attached:
            file = events[at + 1][2].get("ri:filename") if image and at + 1 < len(events) else None  # an image is often named like its file
            if name == "ac:emoticon" and not attrs.get("ac:emoji-fallback"):
                attributes.append(("ac:emoji-fallback", attrs.get("ac:name", "")))
            attributes += [(key, value) for key, value in attrs.items() if value != file
                           if (key in _IN_ATTRIBUTES or key == "href" or key.endswith((":href", "-href"))) and not value.startswith("#")]
        at += 1
    yield from ((prompt, "placeholder", True) for prompt in hidden)
    yield from ((part, "macro parameter", False) for value in parameters for part in _divided(value))
    yield from ((part, key, False) for key, value in attributes for part in _divided(value))
    yield from ((part, "text", False) for value in (*texts, "".join(text)) for part in _divided(value))


def compare(texts: Iterator[Given], stored: str) -> Comparison:
    """`texts` as one of the functions above gives them, `stored` all that was written for the unit."""
    inside = bare(stored)
    given = [one for one in texts if bare(one[0])]
    missing = tuple((text, kind) for text, kind, hidden in given if not hidden and bare(text) not in inside)
    left_out = sum(hidden for _, _, hidden in given)
    return Comparison(len(given), len(given) - left_out - len(missing), left_out, missing)
