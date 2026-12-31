"""The description that stands directly above a definition: a doc comment, and in Java the summary of `@Operation`."""

from __future__ import annotations

import json
import textwrap
from collections.abc import Iterable

from gungye_wiki.adapters.route_map.backend import holes
from gungye_wiki.adapters.route_map.syntax import Node, named, text
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.domain.redaction import holds_value
from gungye_wiki.domain.signs import is_word, leading_word
from gungye_wiki.domain.whole_html import WholeHtml

MOST_LETTERS = 300
MOST_READ = 2_000  # letters of a comment; its first sentences stand far before that
MOST_TAGS = 100  # `html.parser` needs the square of the time for many tags that never end
MORE = " …"  # ends a comment that was longer

_SAYS = ("description", "desc", "summary", "brief")  # tags whose text is the description itself
_SECTIONS = frozenset(
    "args|arguments|parameters|params|return|returns|raises|throws|yields|example|examples|attributes|see also".split("|"))
# Of a comment that speaks of the whole file, or to a tool.
_NO_DESCRIPTION = ("copyright", "all rights reserved", "spdx-", "licensed under", "licenced under", "eslint-", "prettier-ignore",
                   "istanbul ignore", "c8 ignore", "@ts-", "@license", "@licence", "@fileoverview")
_OF_THE_FILE = ("overview", "file")
_COMMENTS = ("comment", "block_comment", "line_comment")
# What a definition may be the first part of, with the comment above the whole.
_AROUND = ("variable_declaration", "lexical_declaration", "export_statement", "expression_statement")


def comment_of(node: Node) -> str:
    return joined([_operation(node), described(_above(node))])


def _whole(node: Node) -> Node | None:
    """The statement that `node` is the first part of; None for the second name of `const a = …, b = …`."""
    while node.parent is not None and node.parent.type in _AROUND:
        first = next((n for n in named(node.parent) if n.type not in (*_COMMENTS, "decorator")), None)
        if first is None or first.start_byte != node.start_byte:
            return None
        node = node.parent
    return node


def first_line(node: Node) -> int:
    """Where a definition begins with what stands directly above it, from 1: decorators, comments, ways to call it."""
    whole = _whole(node)
    if whole is None:
        return node.start_point.row + 1
    top, before, name = whole.start_point.row, whole.prev_sibling, child(node, "name")
    while before is not None and (before.type in (*_COMMENTS, "decorator") or _is_way_to_call(before, name)) and before.end_point.row >= top - 1:
        above = before.prev_sibling
        if above is not None and above.end_point.row == before.start_point.row:
            break  # it stands behind other code on its line
        top, before = before.start_point.row, above
    return top + 1


def _is_way_to_call(node: Node, name: Node | None) -> bool:
    """`function open(file: string): void;` above the one with a body, in TypeScript."""
    node = child(node, "declaration") or node
    return name is not None and node.type in ("function_signature", "method_signature") and text(child(node, "name")) == text(name)


def _above(node: Node) -> str:
    if (node := _whole(node)) is None:
        return ""
    top, before = node.start_point.row, node.prev_sibling
    while before is not None and before.type in (*_COMMENTS, "decorator") and before.end_point.row >= top - 1:
        if before.type != "decorator" and (said := text(before)).startswith("/**"):
            return said
        top, before = before.start_point.row, before.prev_sibling
    return ""


def _operation(node: Node) -> str:
    for modifiers in (n for n in named(node) if n.type == "modifiers"):
        for mark in named(modifiers):
            if mark.type != "annotation" or text(child(mark, "name")).rpartition(".")[2] != "Operation":
                continue
            for pair in named(child(mark, "arguments")):
                value = child(pair, "value") if pair.type == "element_value_pair" else None
                if value is not None and value.type == "string_literal" and text(child(pair, "key")) == "summary":
                    return described(_string(text(value)))
    return ""


def _string(literal: str) -> str:
    """What a Java string says; its escapes are those of JSON, and one with others is not read."""
    try:
        return str(json.loads(literal, strict=False))
    except ValueError:
        return ""


class _Words(WholeHtml):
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
    try:
        words.feed(text)
        words.close()
    except AssertionError:  # how the parser refuses a declaration like `<![` that has no name
        return ""
    return "".join(words.said)


def _describes_nothing(raw: str) -> bool:
    raw = raw.lower()
    return any(sign in raw for sign in _NO_DESCRIPTION) or any(leading_word(part) in _OF_THE_FILE for part in raw.split("@")[1:])


def _begins_tag(line: str) -> bool:
    """`@param id`, `:param id: the order`, `\\param id: ..`"""
    name, colon, rest = line[1:].partition(":")
    return is_word(name[:1]) and (line[0] == "@" or line[0] in ":\\" and bool(colon) and not rest[:1].strip())


def _without_links(text: str) -> str:
    """`{@link Order}` as `Order`."""
    made, at = "", 0
    for start, end, inside in holes(text):
        if inside.startswith("@") and (tag := leading_word(inside[1:])):
            made, at = made + text[at:start] + inside[1 + len(tag):], end
    return made + text[at:]


def described(raw: str) -> str:
    """What a doc comment says about the definition below it, on one line; empty when it says nothing of it."""
    raw = raw.strip()[:MOST_READ]
    if _describes_nothing(raw) or raw.count("<") > MOST_TAGS:
        return ""
    said: list[str] = []
    for line in raw.removeprefix("/**").removesuffix("*/").rstrip("*").splitlines():
        line = line.strip().removeprefix("*").strip()
        if line.startswith("@") and (tag := leading_word(line[1:])).lower() in _SAYS:
            line = line[1 + len(tag):].lstrip(" :")
        if _begins_tag(line) or line.removesuffix(":").removesuffix(" ").lower() in _SECTIONS:
            break
        said.append(line)
    words = _without_markup(_without_links(" ".join(said))).replace("/*", " ").replace("*/", " ")
    words = " ".join(words.split())
    return words if any(c.isalpha() for c in words) else ""


def joined(parts: Iterable[str]) -> str:
    """Several descriptions of one definition as one, each thing said once; empty when one holds a value like a key."""
    kept: list[str] = []
    for part in filter(None, parts):
        if not any(part.rstrip(". ") in other for other in kept):
            kept = [other for other in kept if other.rstrip(". ") not in part] + [part]
    words = " ".join(p if p.endswith((".", "!", "?")) or p is kept[-1] else f"{p}." for p in kept)
    return "" if holds_value(words) else textwrap.shorten(words, MOST_LETTERS, placeholder=MORE)
