"""Angular templates: the calls written in them, and the component each one belongs to.

The Angular language server answers for a template only when the compiler accepts its
component. Libraries are not installed, so the copy the server gets keeps of each
decorator just the selector and the template; positions stay the same.

HTML does not know the blocks of Angular (`@if (..) {`, `@let`). Where one begins and ends is
found as the compiler of Angular does it, sign by sign; what stands in it the TypeScript grammar reads.
"""

from __future__ import annotations

import posixpath
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass

from gungye_wiki.adapters.call_graph.markup import (
    Expression, Piece, Scope, Shown, Tag, Token, Use, line_starts, markup, piece, tokens, widened)
from gungye_wiki.adapters.call_graph.sites import Site
from gungye_wiki.adapters.route_map.syntax import Node, named, required, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child

_KEPT = ("selector", "template", "templateUrl")
_EMPTY = frozenset("area base br col embed hr img input link meta param source track wbr".split())
_BLOCKS = ("if", "else", "for", "empty", "switch", "case", "default", "defer", "placeholder", "loading", "error")
_BLANK = b" \t\r\n"


class _Finder:
    """What stands in the text between tags: `{{ }}`, `@let`, a block and its braces."""

    def __init__(self) -> None:
        self._vain: dict[bytes, int] = {}  # sign -> up to where it was sought and is not there

    def _until(self, data: bytes, at: int, sign: bytes) -> int:
        """Where `sign` stands outside quotes and brackets of its kind; -1 without one, or when a tag starts before."""
        if at < self._vain.get(sign, 0):
            return -1
        quote = depth = 0
        while at < len(data):
            one = data[at]
            if sign == b"}}" and one == 60 and (data[at + 1:at + 2].isalpha() or data[at + 1:at + 2] in (b"/", b"!")):
                break
            if quote:
                at += one == 92
                quote = 0 if one == quote else quote
            elif depth == 0 and data.startswith(sign, at):
                return at
            elif one in b"'\"`":
                quote = one
            elif sign == b")":
                depth += (one == 40) - (one == 41)
            at += 1
        self._vain[sign] = at
        return -1

    def __call__(self, data: bytes, at: int, end: int) -> Shown | None:
        while at < end:
            one = data[at]
            if one == 123 and data.startswith(b"{{", at) and data[at + 2:at + 3] != b"{":
                stop = self._until(data, at + 2, b"}}")
                if stop >= 0:
                    return Shown("shown", at, at + 2, stop, stop + 2)
                at += 1
            elif one in b"{}":
                return Shown(chr(one), at, at, at, at + 1)
            elif one == 64 and (found := self._block(data, at)) is not None:
                return found
            at += 1
        return None

    def _block(self, data: bytes, start: int) -> Shown | None:
        def word(at: int) -> int:
            while data[at:at + 1].isalpha():
                at += 1
            return at

        def blank(at: int) -> int:
            while data[at:at + 1] and data[at] in _BLANK:
                at += 1
            return at

        at = word(start + 1)
        name = data[start + 1:at].decode()
        if name == "let" and blank(at) > at:
            stop = self._until(data, at, b";")
            return Shown("let", start, at, stop, stop + 1) if stop >= 0 else None
        if name not in _BLOCKS:
            return None
        if name == "else" and data[blank(at):word(blank(at))] == b"if":
            name, at = "if", word(blank(at))
        begin = stop = after = blank(at)
        if data[begin:begin + 1] == b"(":
            begin += 1
            stop = self._until(data, begin, b")")
            if stop < 0:
                return None
            after = blank(stop + 1)
            if data[after:after + 1] != b"{":
                return Shown(name, start, begin, stop, stop + 1)
        elif data[begin:begin + 1] != b"{":
            return None
        return Shown(name + "{", start, begin, stop, after + 1)


def _without_pipes(data: bytes) -> bytes:
    """`x | date:'short'` as `x | date|'short'`: an argument of a pipe is no TypeScript."""
    if b"|" not in data or b":" not in data:
        return data
    made, around = bytearray(data), [-1]  # for each bracket: open `?` behind the pipe, -1 without a pipe
    for token in tokens(data):
        if token.type in ("(", "[", "{", "${"):
            around.append(-1)
        elif token.type in (")", "]", "}"):
            if len(around) > 1:
                around.pop()
        elif token.type == "|":
            around[-1] = 0
        elif token.type in (",", ";"):
            around[-1] = -1
        elif token.type == "?" and around[-1] >= 0:
            around[-1] += 1
        elif token.type == ":" and around[-1] >= 0:
            if around[-1]:
                around[-1] -= 1
            else:
                made[token.start] = 124
    return bytes(made)


def _calls(source: Piece, scope: Scope, *, event: bool = False) -> Iterator[Use]:
    if b"(" in source.data or b"`" in source.data:
        yield from Expression(source.reading(_without_pipes(source.data)), statements=event).calls(scope)


def _parts(source: Piece, *signs: str) -> Iterator[list[Token]]:
    """The words between the signs that stand outside all brackets; `let` and `else` begin a part of their own."""
    part: list[Token] = []
    for token in tokens(source.data):
        first = signs != (";",) and token.text in ("let", "else")
        if token.depth == 0 and (token.type in signs or first):
            if part:
                yield part
            part = [token] if first else []
        else:
            part.append(token)
    if part:
        yield part


def _whole(source: Piece, part: list[Token]) -> Piece:
    return source.part(part[0].start, part[-1].end) if part else source.part(0, 0)


def _named_as(part: list[Token]) -> tuple[list[Token], set[str]]:
    """`x() as y` -> `x()` and the name."""
    for at, token in enumerate(part):
        if token.depth == 0 and token.text == "as" and at + 1 < len(part):
            return part[:at], {part[at + 1].text}
    return part, set()


def _of_star(source: Piece) -> tuple[set[str], list[Piece]]:
    """Names and expressions of `*ngFor="let x of xs(); trackBy: f; let i = index"`."""
    names, found = set(), []
    for number, part in enumerate(_parts(source, ";", ",")):
        keyed = number > 0
        if part[0].text == "let":
            names |= {t.text for t in part[1:2]}
            part, keyed = part[2:], True
            if part and part[0].type == "=":
                continue
        if keyed:
            part = part[1:]
            part = part[1:] if part and part[0].type == ":" else part
        part, more = _named_as(part)
        names |= more
        found.append(_whole(source, part))
    return names, found


def _of_block(kind: str, source: Piece) -> tuple[set[str], list[Piece], list[Piece]]:
    """(names that hold in the block, expressions outside those names, expressions with them)."""
    names, outer, inner = set(), [], []
    for number, part in enumerate(_parts(source, ";")):
        if kind == "for" and number == 0:
            at = next((n for n, t in enumerate(part) if t.text == "of"), len(part))
            names |= {t.text for t in part[:at] if t.type == "identifier"}
            outer.append(_whole(source, part[at + 1:]))
        elif part[0].text == "let":
            names |= {a.text for a, b in zip(part, part[1:]) if b.type == "=" and b.depth == 0}
        elif kind == "for":
            inner.append(_whole(source, part[1:]))  # behind `track`
        elif kind == "defer":
            at = next((n for n, t in enumerate(part[:2]) if t.text == "when"), len(part))
            outer.append(_whole(source, part[at + 1:]))
        elif kind in ("if", "switch", "case"):
            part, more = _named_as(part)
            names |= more
            outer.append(_whole(source, part))
    return names, outer, inner


def _of_tag(tag: Tag, view: Scope) -> tuple[Scope, list[tuple[Piece, Scope, bool]]]:
    """The view inside the tag, and (expression, its view, it is an event) for each attribute."""
    found: list[tuple[Piece, Scope, bool]] = []
    stars = [(name, value) for name, value in tag.attributes if name.startswith("*")]
    own = Scope(view) if stars else view
    for _, value in stars:
        if value is not None:
            names, given = _of_star(value)
            own.names |= names
            found += [(one, view, False) for one in given]
    inner = Scope(own) if tag.name == "ng-template" else own
    for name, value in tag.attributes:
        if name.startswith(("#", "ref-")):
            own.names.add(name.removeprefix("#").removeprefix("ref-"))
        elif name.startswith("let-"):
            inner.names.add(name[4:])
        elif value is None or name.startswith("*"):
            continue
        elif name.startswith(("(", "[", "on-", "bind-", "bindon-")):
            found.append((value, own, name.startswith(("(", "on-"))))
        else:
            at = value.data.find(b"{{")
            while at >= 0 and (stop := _Finder()._until(value.data, at + 2, b"}}")) >= 0:
                found.append((value.part(at + 2, stop), own, False))
                at = value.data.find(b"{{", stop)
    return inner, found


def _uses(data: bytes) -> Iterator[Use]:
    found: list[tuple[Piece, Scope, bool]] = []
    view, bound = Scope(), True  # not bound: inside `ngNonBindable`
    around: list[tuple[str, Scope, bool]] = []  # what is open: "" for a tag, else its brace
    for what, one in markup(data, _Finder(), _EMPTY):
        if what == "close":
            while around:  # a block that its tag closes was not closed itself
                sign, view, bound = around.pop()
                if not sign:
                    break
        elif isinstance(one, Tag):
            inner, more = _of_tag(one, view)
            found += more if bound else ()
            if not one.empty:
                around.append(("", view, bound))
                view, bound = inner, bound and all(name != "ngNonBindable" for name, _ in one.attributes)
        elif one is None:  # only "close" comes without one
            continue
        elif one.kind == "}":
            if around and around[-1][0]:
                _, view, bound = around.pop()
        elif one.kind == "{":  # of a plural or select
            around.append(("{", view, bound))
        else:
            source, kind = piece(data, one.begin, one.end), one.kind.removesuffix("{")
            inner = view
            if kind == "shown":
                given = [(source, view, False)]
            elif kind == "let":
                equals = source.data.find(b"=")
                if equals < 0:
                    continue
                view.names.add(source.data[:equals].strip().decode("utf-8", "replace"))
                given = [(source.part(equals + 1, len(source.data)), view, False)]
            else:
                names, outside, inside = _of_block(kind, source)
                inner = Scope(view, names)
                given = [*((x, view, False) for x in outside), *((x, inner, False) for x in inside)]
            found += given if bound else ()
            if one.kind.endswith("{"):
                around.append(("{", view, bound))
                view = inner
    # A name of a view holds in all of it, before its place too: so only now.
    for source, scope, event in found:
        yield from _calls(source, scope, event=event)


def template_sites(template: str, whole: str, start: int, caller: str) -> list[Site]:
    """Calls of a template that begins at `start` of the text `whole`."""
    data, blanks = widened(template.encode("utf-8"))
    before = len(whole[:start].encode("utf-8"))
    starts = line_starts(whole.encode("utf-8"))
    found: dict[int, Site] = {}
    for use in _uses(data):
        if use.name == "$any" and use.form == "bare":
            continue
        at = before + use.at - bisect_left(blanks, use.at)
        row = bisect_right(starts, at) - 1
        found[at] = Site(use.name, row, at - starts[row], row + 1, row + 1, caller, "", use.form if use.sure else "other")
    return [found[at] for at in sorted(found)]


@dataclass(frozen=True)
class Component:
    file: str
    name: str
    template_file: str  # "" for a template written in the decorator
    template: str = ""
    start: int = 0  # character of `file` where that template begins


def _decorators(root: Node) -> Iterator[tuple[str, Node, Node | None]]:
    """(name, its object literal, class) of `@Component({..})` and `@NgModule({..})`."""
    for node in walk(root):
        if node.type != "decorator" or not named(node) or named(node)[0].type != "call_expression":
            continue
        call = named(node)[0]
        name = text(child(call, "function"))
        first = named(child(call, "arguments"))[:1]
        if name in ("Component", "NgModule") and first and first[0].type == "object":
            holder = node.parent
            cls = holder if "class" in holder.type else child(holder, "declaration")
            if cls is None:
                cls = next((n for n in named(holder) if "class" in n.type), None)
            yield name, first[0], cls


def components(file: str, source: str, root: Node) -> list[Component]:
    found = []
    for name, options, cls in _decorators(root):
        label = child(cls, "name") if cls is not None else None
        if name != "Component" or label is None:
            continue
        for pair in named(options):
            key, value = child(pair, "key"), required(pair, "value")
            if key is None or text(key) not in ("template", "templateUrl") or value.type not in (
                    "string", "template_string") or any(n.type == "template_substitution" for n in walk(value)):
                continue
            inner = text(value)[1:-1]
            if text(key) == "templateUrl":
                target = posixpath.normpath(posixpath.join(posixpath.dirname(file), inner))
                found.append(Component(file, text(label), target))
            elif "\\" not in inner:
                start = len(source.encode("utf-8")[: value.start_byte + 1].decode("utf-8"))
                found.append(Component(file, text(label), "", inner, start))
    return found


def for_server(source: str, root: Node) -> str:
    """The same text with everything but the template cut out of the decorators."""
    data = bytearray(source.encode("utf-8"))
    for _, options, _ in _decorators(root):
        for entry in options.named_children:
            key = child(entry, "key") if entry.type == "pair" else None
            if key is not None and text(key) in _KEPT:
                continue
            end = entry.end_byte
            after = entry.next_sibling
            if after is not None and after.type == ",":
                end = after.end_byte
            for at in range(entry.start_byte, end):
                if data[at] != 10:
                    data[at] = 32
    return data.decode("utf-8")
