"""Markdown as GitHub reads it (CommonMark with tables), read by markdown-it-py."""

from __future__ import annotations

import gc
import sys
from functools import cache
from typing import TYPE_CHECKING

from kagkit.adapters.program import starter
from kagkit.domain.markdown import Heading, Outline

if TYPE_CHECKING:
    from markdown_it import MarkdownIt


class MarkdownReaderMissing(SystemExit):
    """Ends the command: evidence in a document that nobody could read must not look checked, or changed."""


@cache
def _parser() -> MarkdownIt:
    try:
        from markdown_it import MarkdownIt
    except ImportError:
        from pathlib import Path

        raise MarkdownReaderMissing(
            "FAIL documents are read with the package markdown-it-py, which this Python does not have "
            f"({sys.executable}). Run: {starter(Path(__file__).resolve().parents[2])} install parsers --yes"
        ) from None
    return MarkdownIt("commonmark").enable("table").disable(["inline", "text_join"])  # only the blocks are asked for


def _front_matter_ends(lines: list[str]) -> int:
    """How many lines the fields at the start of a document take. Between two rules stands text, and no `key:`."""
    if lines[0].rstrip() != "---":
        return 0
    for number, line in enumerate(lines[1:], start=1):
        if line.rstrip() in ("---", "..."):
            fields = [row for row in lines[1:number] if row[:1] not in ("", "#", " ", "\t", "-")]
            return number + 1 if fields and lines[1].strip() and all(":" in row for row in fields[:1]) else 0
    return 0


def read_outline(text: str) -> Outline:
    # A lone \r would be a line of its own for the parser and is none for whoever counts the lines here.
    lines = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", " ").split("\n")
    fields = _front_matter_ends(lines)
    parser, collects = _parser(), gc.isenabled()
    gc.disable()  # a big table gives a million objects that all stay: looking through them again and again takes half of the time
    try:
        tokens = parser.parse("\n".join([""] * fields + lines[fields:]))
        headings: dict[int, Heading] = {}
        items: dict[int, int] = {}
        fenced: set[int] = set()
        quotes = 0
        for at, token in enumerate(tokens):
            if token.type == "blockquote_open":
                quotes += 1
            elif token.type == "blockquote_close":
                quotes -= 1
            elif token.map is None:
                continue
            elif token.type == "heading_open" and token.level == 0:
                if title := " ".join(tokens[at + 1].content.split("\n")).strip():
                    headings[token.map[0] + 1] = Heading(int(token.tag[1]), title, token.map[1])
            elif token.type == "list_item_open" and not quotes:
                items.setdefault(token.map[0] + 1, token.map[1])
            elif token.type == "fence":
                fenced.update(range(token.map[0] + 1, token.map[1] + 1))
        return Outline(headings, items, fenced)
    finally:
        if collects:
            gc.enable()
