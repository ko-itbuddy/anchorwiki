"""Split a MySQL script into statements and tokens, keeping line numbers. Standard library only."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import accumulate

from gungye_wiki.domain.signs import leading_word


@dataclass(frozen=True)
class Token:
    kind: str  # word | name (backquoted) | string | punct; of `pieces` also comment, and open for `/*!`
    text: str  # as written
    start: int
    end: int

    @property
    def upper(self) -> str:
        return self.text.upper() if self.kind == "word" else self.text if self.kind == "punct" else ""

    @property
    def value(self) -> str:
        """The name or the string content without its quotes."""
        if self.kind == "name":
            return self.text[1:-1].replace("``", "`")
        if self.kind == "string":
            quote, signs, found = self.text[0], iter(self.text[1:-1]), []
            for sign in signs:
                if sign == "\\":
                    after = next(signs, sign)
                    found.append(_ESCAPES.get(after, after))
                else:
                    found.append(sign)
                    if sign == quote:
                        next(signs, "")  # it is written twice
            return "".join(found)
        return self.text


_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "b": "\b", "Z": "\x1a", "%": "\\%", "_": "\\_"}
_TOKEN = re.compile(
    r"""(?P<space>\s+)
      | (?P<comment>--(?=\s|\Z)[^\n]*|\#[^\n]*|/\*(?!!).*?\*/)
      | (?P<open>/\*!\d*)
      | (?P<close>\*/)
      | (?P<name>`(?:[^`]|``)*`)
      | (?P<string>'(?:[^'\\]|\\.|'')*'|"(?:[^"\\]|\\.|"")*")
      | (?P<word>[\w$@]+)
      | (?P<broken>[`'"]|/\*)
      | (?P<punct>.)
    """,
    re.VERBOSE | re.DOTALL,
)
_MARKS = ("+goose", "+migrate", "migrate:")  # with these a migration tool cuts a file


@dataclass(frozen=True)
class RawStatement:
    tokens: tuple[Token, ...]
    broken: bool = False  # a quote or comment never closes: the rest of the file is in here


def _line_start(text: str, position: int) -> bool:
    return not text[text.rfind("\n", 0, position) + 1 : position].strip()


def line_starts(text: str) -> list[int]:
    return list(accumulate((len(line) + 1 for line in text.split("\n")), initial=0))


def section_of(comment: str) -> str:
    """`up` or `down` for `-- +goose Up`, `-- migrate:down`; "" for any other comment."""
    said = comment.removeprefix("--").strip().lower()
    word = next((leading_word(said[len(mark):].lstrip()) for mark in _MARKS if comment.startswith("--") and said.startswith(mark)), "")
    return word if word in ("up", "down") else ""


def _new_delimiter(text: str, position: int) -> tuple[str, int] | None:
    """(delimiter, end of the line) of the client's command `DELIMITER $$`."""
    if text[position:position + 9].lower() != "delimiter" or not _line_start(text, position):
        return None
    end = text.find("\n", position)
    end = len(text) if end < 0 else end
    command, *given = text[position:end].split()
    return (given[0], end) if given and len(command) == 9 else None


def split(text: str) -> Iterator[RawStatement]:
    """Statements in file order.

    Version comments (`/*!50100 ... */`) are read as SQL, as the server does. The part of a
    migration file under a "down" marker is left out: it takes the migration back.
    """
    tokens: list[Token] = []
    delimiter, position, down = ";", 0, False

    def finish(broken: bool = False) -> Iterator[RawStatement]:
        nonlocal tokens
        if (tokens or broken) and not down:
            yield RawStatement(tuple(tokens), broken)
        tokens = []

    while position < len(text):
        if not tokens and (command := _new_delimiter(text, position)) is not None:
            delimiter, position = command
            continue
        if text.startswith(delimiter, position):
            yield from finish()
            position += len(delimiter)
            continue
        found = _TOKEN.match(text, position)
        assert found is not None  # `punct` takes any character
        kind, end = str(found.lastgroup), found.end()
        if kind == "comment" and (section := section_of(found.group())):
            yield from finish()
            down = section == "down"
        elif kind == "broken":
            tokens.append(Token("punct", found.group(), position, end))
            yield from finish(broken=True)
            return
        elif kind == "word" and delimiter != ";" and (cut := found.group().find(delimiter)) > 0:
            end = position + cut  # `END$$`: `$` is also a name character
            tokens.append(Token(kind, text[position:end], position, end))
        elif kind in ("word", "name", "string", "punct"):
            tokens.append(Token(kind, found.group(), position, end))
        position = end
    yield from finish()


def pieces(text: str) -> Iterator[Token]:
    """All tokens and comments of a text, whatever statement they are in, also behind a quote that never closes."""
    for found in _TOKEN.finditer(text):
        if found.lastgroup not in ("space", "close"):
            yield Token("punct" if found.lastgroup == "broken" else str(found.lastgroup), found.group(), found.start(), found.end())


def spoken(found: Iterable[Token]) -> list[str]:
    """The words and signs outside comments and the "down" part of a migration; "" stands for a string or a quoted name."""
    words, down = [], False
    for token in found:
        if token.kind == "comment":
            down = {"up": False, "down": True}.get(section_of(token.text), down)
        elif not down:
            words.append(token.upper)
    return words


def inside(found: Iterable[Token], cut: Callable[[str], Iterable[Token]]) -> Iterator[Token]:
    """The tokens, and instead of a string or a function body what stands in it: SQL that is put together at run time."""
    for token in found:
        if token.kind in ("string", "body"):
            yield from inside(cut(token.value), cut)
        elif token.kind != "comment":
            yield token


def phrases(words: Sequence[str], *wanted: str) -> list[int]:
    """Where one of these phrases begins."""
    parts = [phrase.split() for phrase in wanted]
    firsts = {part[0] for part in parts}
    return [i for i, word in enumerate(words) if word in firsts and any(list(words[i:i + len(part)]) == part for part in parts)]


def split_items(tokens: tuple[Token, ...]) -> list[tuple[Token, ...]]:
    """Cut at the commas that are outside every bracket."""
    items: list[list[Token]] = [[]]
    depth = 0
    for token in tokens:
        if token.upper == "(":
            depth += 1
        elif token.upper == ")":
            depth -= 1
        if token.upper == "," and depth == 0:
            items.append([])
        else:
            items[-1].append(token)
    return [tuple(item) for item in items]


def closing(tokens: tuple[Token, ...], opening: int) -> int | None:
    """Index of the bracket that closes the one at `opening`."""
    depth = 0
    for index in range(opening, len(tokens)):
        if tokens[index].upper == "(":
            depth += 1
        elif tokens[index].upper == ")":
            depth -= 1
            if depth == 0:
                return index
    return None
