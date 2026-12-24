"""Compares what a service gave with what was stored, text by text.

It finds the texts of an answer in its own way and shares no code with the converters: a fault there must not
hide itself here.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

_CDATA = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.DOTALL)
_TAG = re.compile(r"<[^>]*>")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_PLACEHOLDER = re.compile(r"<ac:placeholder\b[^>]*>(.*?)</ac:placeholder>", re.DOTALL)
_ATTACHED_IMAGE = re.compile(r"<ac:image\b[^>]*>\s*<ri:attachment\b[^>]*>")  # counted as a picture, not as a text
_FORM_ONLY = re.compile(
    r"<(ac:task-id|ac:task-uuid|ac:task-status|ac:adf-attribute|ac:adf-fallback)\b[^>]*(?<!/)>.*?</\1>", re.DOTALL
)
_PARAMETER = re.compile(r'<ac:parameter\b[^>]*ac:name="([^"]*)"[^>]*>(.*?)</ac:parameter>', re.DOTALL)
_SHOWN_PARAMETERS = frozenset({"title", "key"})
_IN_ATTRIBUTES = re.compile(r'(ri:content-title|ri:filename|datetime|ac:emoji-fallback|\bhref)="([^"]*)"')
_ENTITY = re.compile(r"&(#\d+|#[xX][0-9A-Fa-f]+|\w+);")
_SIGNS = re.compile(r"[\s\\]|~~")
_ADF_TEXTS = ("text", "title", "url", "alt")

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


def _bare(text: str) -> str:
    """Without what only gives a text its form: spaces, escapes and the marks of struck text."""
    return _SIGNS.sub("", text)


def figma_texts(node: dict[str, Any], hidden: bool = False) -> Iterator[Given]:
    """Every text of a layer and of those below it, and whether it is hidden on the screen."""
    hidden = hidden or node.get("visible") is False
    if node.get("characters"):
        yield str(node["characters"]), str(node.get("type") or "?"), hidden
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
            yield str((mark.get("attrs") or {}).get("href") or ""), "link", False
    attrs = node.get("attrs") or {}
    if node.get("type") == "date" and str(attrs.get("timestamp") or "").lstrip("-").isdigit():
        yield str((datetime(1970, 1, 1) + timedelta(milliseconds=int(attrs["timestamp"]))).date()), "date", False
    names = [name for name in _ADF_TEXTS if attrs.get(name)] or (["shortName"] if attrs.get("shortName") else [])
    for name in names:
        yield str(attrs[name]), str(node.get("type") or "?"), False
    yield from adf_texts(node.get("content"))


def _plain(markup: str) -> Iterator[str]:
    for text in _TAG.split(markup):
        # An entity divides a text: the letters on both sides are compared, the sign itself is not.
        yield from (part for at, part in enumerate(_ENTITY.split(text)) if at % 2 == 0)


def storage_texts(xhtml: str) -> Iterator[Given]:
    rest = _COMMENT.sub("", xhtml)
    for source in _CDATA.findall(rest):
        for line in source.splitlines():
            yield line, "code", False
    rest = _CDATA.sub("<x/>", rest)
    for prompt in _PLACEHOLDER.findall(rest):
        yield " ".join(_TAG.sub(" ", prompt).split()), "placeholder", True
    rest = _ATTACHED_IMAGE.sub("<x>", _PLACEHOLDER.sub("<x/>", rest))
    if "<ac:adf-content" not in rest:
        rest = rest.replace("ac:adf-fallback", "x")
    rest = _FORM_ONLY.sub("<x/>", rest)
    for name, value in _PARAMETER.findall(rest):
        if name.lower() in _SHOWN_PARAMETERS:
            yield from ((text, "macro parameter", False) for text in _plain(value))
    rest = _PARAMETER.sub("<x/>", rest)
    for name, value in _IN_ATTRIBUTES.findall(rest):
        if not value.startswith("#"):
            yield from ((part, name, False) for part in _plain(value))
    yield from ((text, "text", False) for text in _plain(rest))


def compare(texts: Iterator[Given], stored: str) -> Comparison:
    """`texts` as one of the functions above gives them, `stored` all that was written for the unit."""
    inside = _bare(stored)
    given = [one for one in texts if _bare(one[0])]
    missing = tuple((text, kind) for text, kind, hidden in given if not hidden and _bare(text) not in inside)
    left_out = sum(hidden for _, _, hidden in given)
    return Comparison(len(given), len(given) - left_out - len(missing), left_out, missing)
