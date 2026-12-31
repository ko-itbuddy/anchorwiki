"""Markup and the expressions written in it, for Vue and Angular templates.

The tags come from the HTML grammar, each expression from the TypeScript grammar. What HTML does
not know (`{{ a<b }}`, `@if (a<b) {`) would break its tags, so such a piece is covered with
letters before the grammar reads the text. Positions are bytes of the text given, everywhere.
"""

from __future__ import annotations

import html
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

from gungye_wiki.adapters.route_map.syntax import Node, has_syntax_error, named, parse_loosely, text, walk, required
from gungye_wiki.adapters.route_map.syntax import field as child

_TURNS = 12  # of reading again after covering; the first ones cover one piece each
_ONE_EACH = 5
_LONGEST_ENTITY = 32
_LONGEST = 100_000  # bytes of one expression; more is no code of a person, and quotes alone take the grammar minutes
_NO_TAGS = frozenset(("comment", "doctype", "raw_text"))
_TAGS = _NO_TAGS | {"start_tag", "self_closing_tag", "end_tag", "erroneous_end_tag"}
_LETTERS = frozenset(b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
_NAME_ENDS = frozenset(b" \t\r\n\f/><")
_BLANKS = tuple(bytes((c,)) for c in _NAME_ENDS)
_OPEN, _CLOSE = ("(", "[", "{", "${"), (")", "]", "}")
_FUNCTIONS = ("arrow_function", "function_expression", "generator_function", "function_declaration", "method_definition")


@dataclass
class Scope:
    """Names that a part of a template, or of an expression, gives a meaning of its own."""

    up: Scope | None = None
    names: set[str] = field(default_factory=set)

    def has(self, name: str) -> bool:
        at: Scope | None = self
        while at is not None:
            if name in at.names:
                return True
            while at.up is not None and not at.up.names:
                at.up = at.up.up
            at = at.up
        return False


@dataclass(frozen=True)
class Piece:
    """A part of the text with its entities resolved, and where each byte of it came from."""

    data: bytes
    start: int
    shifts: tuple[tuple[int, int], ...] = ()  # (byte of the resolved text, bytes the source has more before it)
    skipped: int = 0  # bytes of the resolved text before this part

    def where(self, at: int) -> int:
        at += self.skipped
        found = bisect_right(self.shifts, (at, 1 << 60))
        return self.start + at + (self.shifts[found - 1][1] if found else 0)

    def part(self, begin: int, end: int) -> Piece:
        return Piece(self.data[begin:end], self.start, self.shifts, self.skipped + begin)

    def reading(self, data: bytes) -> Piece:
        """The same place, with other signs of the same length."""
        return Piece(data, self.start, self.shifts, self.skipped)


def piece(data: bytes, begin: int, end: int) -> Piece:
    raw = data[begin:end]
    if b"&" not in raw:
        return Piece(raw, begin)
    made, shifts, at, more = bytearray(), [], 0, 0
    while (found := raw.find(b"&", at)) >= 0:
        made += raw[at:found]
        stop = raw.find(b";", found, found + _LONGEST_ENTITY)
        written = raw[found:stop + 1].decode("utf-8", "replace") if stop > 0 else ""
        meant = html.unescape(written)
        if meant == written or meant.endswith(";") and written != "&semi;":
            made += b"&"
            at = found + 1
            continue
        made += meant.encode("utf-8", "replace")
        at = stop + 1
        more = at - len(made)
        shifts.append((len(made), more))
    return Piece(bytes(made + raw[at:]), begin, tuple(shifts))


def line_starts(data: bytes) -> list[int]:
    found = [0]
    while (at := data.find(b"\n", found[-1]) + 1) > 0:
        found.append(at)
    return found


# --- tags -----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Shown:
    """Something in the text between tags that HTML does not know. `begin`..`end` is its expression."""

    kind: str
    start: int
    begin: int
    end: int
    stop: int  # where the text goes on


@dataclass(frozen=True)
class Tag:
    name: str
    attributes: tuple[tuple[str, Piece | None], ...]
    empty: bool  # nothing stands inside it
    at: int = 0  # where its name begins


# (text, from, to) -> the first thing that starts there, wherever it ends
Finder = Callable[[bytes, int, int], "Shown | None"]


@dataclass(frozen=True)
class _Name:
    text: str
    end: int
    closes: bool


def widened(data: bytes) -> tuple[bytes, list[int]]:
    """The text with a blank more in each `<a`, which gives `_calm` its room, and where those blanks are."""
    made, places, last = bytearray(), [], 0
    at = data.find(b"<")
    while at >= 0:
        if data[at + 1:at + 2].isalpha() and data[at + 2:at + 3] in _BLANKS:
            made += data[last:at + 2]
            places.append(len(made))
            made += b" "
            last = at + 2
        at = data.find(b"<", at + 1)
    return bytes(made + data[last:]), places


def _calm(data: bytes) -> tuple[bytearray, dict[int, _Name]]:
    """The text as the grammar reads it without a doubt, and the name of each tag by its place.

    HTML closes some elements by itself and the grammar gives up at an end tag too many; Vue and
    Angular do neither. So each tag is handed over as one without content: `<br`, the rest of the
    name an attribute.
    """
    calm, names = bytearray(data.replace(b"&", b"x")), {}
    ended = data.rfind(b"-->")
    at = data.find(b"<")
    while at >= 0:
        closes = data[at + 1:at + 2] == b"/"
        begin = end = at + 1 + closes
        if begin < len(data) and data[begin] in _LETTERS:
            while end < len(data) and data[end] not in _NAME_ENDS:
                end += 1
            name = data[begin:end].decode("utf-8", "replace")
            names[at] = _Name(name, end, closes)
            if name.endswith("--"):
                pass  # `<!--b>..</b-->`: the end of a comment
            elif name.lower() not in ("script", "style"):
                room = max(end, at + 3)  # `widened` left a blank behind one letter
                calm[at + 1:room] = (b"br " + b"x" * (room - at))[:room - at - 1]
        elif data[at + 1:at + 2] != b"!" or at > ended and data.startswith(b"<!--", at):
            calm[at] = 120  # to HTML this is text; a comment without an end would be sought again and again
        at = data.find(b"<", at + 1)
    return calm, names


def _runs(root: Node, size: int) -> Iterator[tuple[Node | None, int, int]]:
    """The tags, and between them the text (no node), in order."""
    last, stack = 0, [root]
    while stack:
        node = stack.pop()
        if node.type in _TAGS:
            if node.start_byte > last:
                yield None, last, node.start_byte
            last = max(last, node.end_byte)
            if node.type not in _NO_TAGS:
                yield node, node.start_byte, last
        else:
            stack.extend(reversed(node.children))
    if size > last:
        yield None, last, size


def _tag(data: bytes, node: Node, name: _Name, empty: bool) -> Tag:
    found = []
    for one in node.children:
        if one.type == "attribute" and one.start_byte >= name.end:
            sign = next((c for c in one.children if c.type == "="), None)
            label = data[one.start_byte:sign.start_byte if sign is not None else one.end_byte]
            value, last = None, one.children[-1]
            if sign is not None:
                quoted = last.type == "quoted_attribute_value"
                value = piece(data, last.start_byte + quoted, last.end_byte - quoted)
            found.append((label.decode("utf-8", "replace").strip(), value))
    return Tag(name.text, tuple(found), empty or node.type == "self_closing_tag", node.start_byte + 1)


def markup(data: bytes, finder: Finder, empty: frozenset[str]) -> Iterator[tuple[str, Tag | Shown | None]]:
    """`open`, `shown` and `close`, in the order of the text; each `open` that is not empty has its `close`."""
    calm, names = _calm(data)
    signs, done = list(names), set()  # places of `<a` and `</a`; what is covered already
    turn = 0
    while True:
        root = parse_loosely("html", bytes(calm))
        past, covered = 0, False
        for node, begin, end in _runs(root, len(data)):
            at = max(begin, past)
            while node is None and at < end and (found := finder(data, at, end)) is not None:
                sign = bisect_right(signs, found.start)
                inside = sign < len(signs) and signs[sign] < found.stop
                if found.start not in done and (inside or found.stop > end):  # HTML saw a tag in it, whole or broken
                    done.add(found.start)
                    calm[found.start:found.stop] = b"x" * (found.stop - found.start)
                    past, covered = found.stop, True
                at = found.stop
            if covered and turn < _ONE_EACH:
                break
        turn += 1
        if not covered or turn == _TURNS:
            break
    past, still = 0, []
    count: Counter[str] = Counter()
    for node, begin, end in _runs(root, len(data)):
        if node is None:
            at = max(begin, past)
            while at < end and (found := finder(data, at, end)) is not None:
                yield "shown", found
                past = at = found.stop
        elif (name := names.get(begin)) is None:
            continue
        elif not name.closes:
            tag = _tag(data, node, name, name.text in empty)
            yield "open", tag
            if not tag.empty:
                still.append(name.text)
                count[name.text] += 1
        elif count[name.text]:  # an end tag of nothing that is open is no more than text
            while True:
                last = still.pop()
                count[last] -= 1
                yield "close", None
                if last == name.text:
                    break
    for _ in still:
        yield "close", None


# --- expressions ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Token:
    type: str
    text: str
    start: int
    end: int
    depth: int  # of the brackets around it


@dataclass(frozen=True)
class Use:
    at: int
    name: str
    form: str  # bare `f()`, self `this.f()`, or other
    sure: bool = True  # False for a hidden name, or in an expression that the grammar does not read whole


def _parsed(data: bytes) -> Node:
    return parse_loosely("typescript", data if len(data) <= _LONGEST else b"(")


def tokens(data: bytes) -> list[Token]:
    """The words and signs of any text made of expressions."""
    found, depth, stack = [], 0, [_parsed(data)]
    while stack:
        node = stack.pop()
        if node.children:
            stack.extend(reversed(node.children))
        elif node.type != "comment" and node.end_byte > node.start_byte:
            depth = max(0, depth - (node.type in _CLOSE))
            found.append(Token(node.type, "" if node.type == "string_fragment" else text(node),
                               node.start_byte, node.end_byte, depth))
            depth += node.type in _OPEN
    return found


def bound(pattern: Node | None) -> set[str]:
    """Names that a parameter or the left side of a declaration makes."""
    found, stack = set(), [pattern] if pattern is not None else []
    while stack:
        node = stack.pop()
        if node.type in ("identifier", "shorthand_property_identifier_pattern"):
            found.add(text(node))
        elif node.type in ("assignment_pattern", "object_assignment_pattern"):
            stack.append(child(node, "left"))
        elif node.type == "pair_pattern":
            stack.append(child(node, "value"))
        elif node.type in ("required_parameter", "optional_parameter"):
            stack.append(child(node, "pattern"))
        elif node.type in ("formal_parameters", "object_pattern", "array_pattern", "rest_pattern"):
            stack.extend(named(node))
    return found


def _made(node: Node) -> set[str]:
    """Names that hold inside `node` only."""
    kind = node.type
    if kind in _FUNCTIONS:
        own = bound(child(node, "name")) if kind != "function_declaration" else set()
        return own | bound(child(node, "parameters") or child(node, "parameter"))
    if kind == "catch_clause":
        return bound(child(node, "parameter"))
    if kind == "for_in_statement":
        return bound(child(node, "left")) if child(node, "kind") is not None else set()
    found: set[str] = set()
    if kind in ("program", "statement_block", "for_statement", "switch_case"):
        for one in named(node):
            if one.type in ("function_declaration", "class_declaration"):
                found.add(text(child(one, "name")))
            elif one.type == "lexical_declaration":
                for each in named(one):
                    found |= bound(child(each, "name"))
    return found


class Expression:
    """One expression, or the statements of an event handler."""

    def __init__(self, source: Piece, *, statements: bool = False, around: tuple[bytes, bytes] = (b"(", b"\n)")) -> None:
        self.source, self._before = source, len(around[0])
        self.root = _parsed(around[0] + source.data + around[1])
        if has_syntax_error("typescript", self.root) and statements:
            self.root, self._before = _parsed(source.data), 0
        self.broken = has_syntax_error("typescript", self.root)

    def _use(self, called: Node | None, scope: Scope, sure: bool) -> Use | None:
        while called is not None and called.type in ("non_null_expression", "parenthesized_expression") and named(called):
            called = named(called)[0]
        if called is None or called.type not in ("identifier", "member_expression"):
            return None
        name, form = called, "bare"
        if called.type == "member_expression":
            name, holder = child(called, "property"), child(called, "object")
            form = "self" if holder is not None and holder.type == "this" else "other"
        elif scope.has(text(name)):
            sure = False
        return Use(self.source.where(name.start_byte - self._before), text(name), form, sure and not self.broken)

    def handler(self, scope: Scope) -> Use | None:
        """The function that stands there without a call: `@click="save"`."""
        found = named(self.root)
        while len(found) == 1 and found[0].type in ("expression_statement", "parenthesized_expression"):
            found = named(found[0])
        return self._use(found[0], scope, True) if len(found) == 1 else None

    def calls(self, scope: Scope, *, filters: bool = False) -> Iterator[Use]:
        """Each call; with `filters`, a call behind `|` is one of a filter and never sure."""
        everywhere = Scope(scope)
        for node in walk(self.root):
            if node.type == "variable_declaration":
                for one in named(node):
                    everywhere.names |= bound(child(one, "name"))
        stack = [(self.root, everywhere, True)]
        while stack:
            node, hidden, sure = stack.pop()
            if names := _made(node):
                hidden = Scope(hidden, names)
            if node.type in ("call_expression", "new_expression"):
                found = self._use(child(node, "function") or child(node, "constructor"), hidden, sure)
                if found is not None:
                    yield found
            right = child(node, "right") if filters and node.type == "binary_expression" \
                and required(node, "operator").type == "|" else None
            stack.extend((n, hidden, right is None or n != right) for n in reversed(node.named_children))


def calls_in(source: Piece, scope: Scope, *, filters: bool = False) -> Iterator[Use]:
    """The calls of one expression; the grammar is asked only where one can stand."""
    if any(sign in source.data for sign in (b"(", b"`", b"new")):
        yield from Expression(source).calls(scope, filters=filters)


def parameters(source: Piece) -> tuple[set[str], Expression]:
    """Names made by the parameters written in `source`, and the text itself for the calls in their defaults."""
    whole = source.data.strip().startswith(b"(")
    read = Expression(source, around=(b"", b" => 0") if whole else (b"(", b"\n) => 0"))
    if read.broken:
        return {t.text for t in tokens(source.data) if t.type.endswith(("identifier", "pattern"))}, read
    return set().union(*(_made(n) for n in walk(read.root) if n.type == "arrow_function")), read


def split_at(source: Piece, words: Iterable[str]) -> tuple[Piece, Piece] | None:
    """What stands before and after the first of `words` outside all brackets."""
    for token in tokens(source.data):
        if token.depth == 0 and token.start and token.text in words:
            return source.part(0, token.start), source.part(token.end, len(source.data))
    return None
