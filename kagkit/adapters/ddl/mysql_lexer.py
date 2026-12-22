"""Split a MySQL script into statements and tokens, keeping line numbers. Standard library only."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass


@dataclass(frozen=True)
class Token:
    kind: str  # word | name (backquoted) | string | punct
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
            quote, body = self.text[0], self.text[1:-1]
            return re.sub(
                r"\\(.)|" + quote * 2,
                lambda m: quote if m.group(1) is None else _ESCAPES.get(m.group(1), m.group(1)),
                body,
                flags=re.DOTALL,
            )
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
_DELIMITER = re.compile(r"[ \t]*delimiter[ \t]+(\S+)[^\n]*", re.IGNORECASE)
_SECTION = re.compile(r"--\s*(?:\+goose|\+migrate|migrate:)\s*(up|down)\b", re.IGNORECASE)


@dataclass(frozen=True)
class RawStatement:
    tokens: tuple[Token, ...]
    broken: bool = False  # a quote or comment never closes: the rest of the file is in here


def _line_start(text: str, position: int) -> bool:
    return not text[text.rfind("\n", 0, position) + 1 : position].strip()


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
        if not tokens and (command := _DELIMITER.match(text, position)) and _line_start(text, position):
            delimiter, position = command.group(1), command.end()
            continue
        if text.startswith(delimiter, position):
            yield from finish()
            position += len(delimiter)
            continue
        found = _TOKEN.match(text, position)
        assert found is not None  # `punct` takes any character
        kind, end = str(found.lastgroup), found.end()
        if kind == "comment" and (section := _SECTION.match(found.group())):
            yield from finish()
            down = section.group(1).lower() == "down"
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


def blank_comments(text: str) -> str:
    """The text without comments and string contents, for counting words independently."""
    return re.sub(
        r"'(?:[^'\\]|\\.|'')*'|\"(?:[^\"\\]|\\.|\"\")*\"|--(?=\s)[^\n]*|#[^\n]*|/\*(?!!).*?\*/",
        " ",
        text,
        flags=re.DOTALL,
    )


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
