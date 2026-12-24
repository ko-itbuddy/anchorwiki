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
    from markdown_it.rules_block import StateBlock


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
    parser = MarkdownIt("commonmark").enable("table").disable(["inline", "text_join"])  # only the blocks are asked for
    parser.block.ruler.at("html_block", _html_block, {"alt": ["paragraph", "reference", "blockquote"]})
    return parser


def _html_block(state: StateBlock, start: int, end: int, silent: bool) -> bool:
    """Tags end where a heading or fenced code begins. To GitHub all is HTML up to the next empty line, but
    who writes `<orders>` and a heading below it means a heading, and the section would lose its name."""
    from markdown_it.rules_block import fence, heading, html_block
    from markdown_it.rules_block.html_block import HTML_SEQUENCES

    if silent or not html_block(state, start, end, False):
        return silent and html_block(state, start, end, True)
    block = state.tokens[-1]
    first = block.content.split("\n", 1)[0].lstrip()
    if not next(ends for begins, ends, _ in HTML_SEQUENCES if begins.search(first)).search(""):
        return True  # comments, scripts and pre last to their own end, and a line in them is no heading
    for line in range(start + 1, state.line):
        if heading(state, line, end, True) or fence(state, line, end, True):
            state.line = line
            block.map, block.content = [start, line], state.getLines(start, line, state.blkIndent, True)
            break
    return True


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
