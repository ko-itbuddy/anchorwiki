"""Markdown as GitHub reads it (CommonMark with tables), read by markdown-it-py."""

from __future__ import annotations

import gc
import sys
from bisect import bisect_right
from collections.abc import Callable, Iterator
from functools import cache
from itertools import accumulate
from typing import TYPE_CHECKING, Any

from gungye_wiki.adapters.program import starter
from gungye_wiki.domain.markdown import Heading, Outline

if TYPE_CHECKING:
    from markdown_it import MarkdownIt
    from markdown_it.rules_block import StateBlock
    from markdown_it.rules_inline import StateInline
    from markdown_it.token import Token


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


_PLACED = ("link_open", "code_inline", "html_inline")


def _placed(rule: Callable[[StateInline, bool], bool]) -> Callable[[StateInline, bool], bool]:
    """The rule of the parser, whose token also says where it stands: the parser keeps lines for whole blocks only."""
    def at(state: StateInline, silent: bool) -> bool:
        start, before = state.pos, len(state.tokens)
        if not rule(state, silent):
            return False
        if not silent and (token := next((t for t in state.tokens[before:] if t.type in _PLACED), None)):
            token.meta["at"] = (start, state.pos)
        return True
    return at


@cache
def _inline_parser() -> MarkdownIt:
    _parser()  # says what to install
    from markdown_it import MarkdownIt
    from markdown_it.rules_inline import backtick, html_inline, link

    parser = MarkdownIt("commonmark").enable("table").disable("text_join")
    parser.block.ruler.at("html_block", _html_block, {"alt": ["paragraph", "reference", "blockquote"]})
    parser.options["store_labels"] = True  # tells a link by its definition from a link that says where it leads
    parser.normalizeLink = lambda url: url  # type: ignore[method-assign]  # a destination as it is written
    for name, rule in (("backticks", backtick), ("link", link), ("html_inline", html_inline)):
        parser.inline.ruler.at(name, _placed(rule))
    return parser


def _comments(block: str) -> Iterator[tuple[int, int]]:
    """(start, end) of each comment in a block of HTML; one that is not closed takes the rest of the block."""
    start = block.find("<!--")
    while start >= 0:
        end = block.find("-->", start + 2)
        end = len(block) if end < 0 else end + 3
        yield start, end
        start = block.find("<!--", end)


def _rows(content: str) -> list[int]:
    """Where each line of `content` begins, so that the line of a position is found without reading it all again."""
    return list(accumulate((len(row) + 1 for row in content.split("\n")[:-1]), initial=0))


def _columns(content: str, first: int, lines: list[str], seen: dict[int, int]) -> list[int | None]:
    """Where each row of `content` begins in `lines`. `content` begins on line `first`, without the marks of its block.

    Cells of a table share a line: `seen` says how far a line was taken by the ones before.
    """
    columns: list[int | None] = []
    for number, row in enumerate(content.split("\n"), start=first):
        body = row.strip()
        found = lines[number].find(body, seen.get(number, 0))
        if found >= 0:
            seen[number] = found + len(body)
        columns.append(found - (len(row) - len(row.lstrip())) if found >= 0 else None)
    return columns


def _leave_out(cut: dict[int, list[tuple[int, int]]], first: int, rows: list[int], columns: list[int | None], start: int, end: int) -> None:
    """Note where the part from `start` to `end` of a block stands in the lines of the document."""
    top, bottom = bisect_right(rows, start) - 1, bisect_right(rows, end - 1) - 1
    for row in range(top, bottom + 1):
        if (column := columns[row]) is not None:
            begin = column + max(start - rows[row], 0)
            stop = column + (end if row == bottom else rows[row + 1] - 1) - rows[row]
            cut.setdefault(first + row, []).append((max(begin, 0), max(stop, 0)))


def _without(line: str, parts: list[tuple[int, int]]) -> str:
    kept, at = [], 0
    for start, end in sorted(parts):
        kept.append(line[at:start])
        at = max(at, end)
    return " ".join((*kept, line[at:]))


def _inside(tokens: list[Token], env: dict[str, Any], lines: list[str], fields: int) -> tuple[
        list[tuple[int, str]], list[tuple[int, str]], list[str]]:
    """The links, the code in backticks and what each line says, from tokens of the parser that read inside the lines."""
    links: list[tuple[int, str]] = []
    spans: list[tuple[int, str]] = []
    said = list(lines)
    cut: dict[int, list[tuple[int, int]]] = {}
    seen: dict[int, int] = {}
    for token in tokens:
        if token.map is None:
            continue
        first = token.map[0]
        if token.type in ("fence", "code_block"):
            said[first:token.map[1]] = [""] * (min(token.map[1], len(said)) - first)
        elif token.type == "html_block" and "<!--" in token.content:
            block = token.content.removesuffix("\n")
            rows, columns = _rows(block), _columns(block, first, lines, {})
            for start, end in _comments(block):
                _leave_out(cut, first, rows, columns, start, end)
        elif token.type == "inline":
            rows = _rows(token.content)
            columns = _columns(token.content, first, lines, seen) if "<!--" in token.content else []
            for child in token.children or ():
                if "at" not in child.meta:
                    continue
                start, end = child.meta["at"]
                number = first + bisect_right(rows, start)
                if child.type == "code_inline":
                    spans.append((number, child.content))
                elif child.type == "link_open" and "label" not in child.meta:
                    links.append((number, str(child.attrGet("href") or "")))
                elif child.type == "html_inline" and child.content.startswith("<!--"):
                    _leave_out(cut, first, rows, columns, start, end)
    defined = [*((ref["map"][0], ref["href"], label) for label, ref in env.get("references", {}).items()),
               *((ref["map"][0], ref["href"], ref["label"]) for ref in env.get("duplicate_refs", ()))]
    links += [(at + 1, href) for at, href, label in sorted(defined) if at >= fields and not label.startswith("^")]  # [^1]: a footnote
    for number, parts in cut.items():
        said[number] = _without(said[number], parts)
    return links, spans, said


def _front_matter_ends(lines: list[str]) -> int:
    """How many lines the fields at the start of a document take. Between two rules stands text, and no `key:`."""
    if lines[0].rstrip() != "---":
        return 0
    for number, line in enumerate(lines[1:], start=1):
        if line.rstrip() in ("---", "..."):
            fields = [row for row in lines[1:number] if row[:1] not in ("", "#", " ", "\t", "-")]
            return number + 1 if fields and lines[1].strip() and all(":" in row for row in fields[:1]) else 0
    return 0


def read_outline(text: str, inline: bool = False) -> Outline:
    # A lone \r would be a line of its own for the parser and is none for whoever counts the lines here.
    lines = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", " ").split("\n")
    fields = _front_matter_ends(lines)
    parser, collects = _inline_parser() if inline else _parser(), gc.isenabled()
    gc.disable()  # a big table gives a million objects that all stay: looking through them again and again takes half of the time
    try:
        env: dict[str, Any] = {}
        tokens = parser.parse("\n".join([""] * fields + lines[fields:]), env)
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
        return Outline(headings, items, fenced, *(_inside(tokens, env, lines, fields) if inline else ()))
    finally:
        if collects:
            gc.enable()
