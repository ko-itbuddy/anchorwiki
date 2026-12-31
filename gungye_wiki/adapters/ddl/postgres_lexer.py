"""Split a PostgreSQL script into statements and tokens, keeping line numbers. Standard library only."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from gungye_wiki.adapters.ddl.mysql_lexer import RawStatement, Token, section_of


@dataclass(frozen=True)
class PgToken(Token):
    """kind: word | name (double-quoted) | string | body (dollar-quoted) | punct"""

    @property
    def value(self) -> str:
        """The name as the server knows it (an unquoted one in lower case), or the string's content."""
        if self.kind == "word":
            return self.text.lower()
        if self.kind == "name":
            return self.text[1:-1].replace('""', '"')
        if self.kind == "string":
            return self.text[self.text.index("'") + 1 : -1].replace("''", "'")
        if self.kind == "body":
            size = self.text.index("$", 1) + 1
            return self.text[size:-size]
        return self.text


_TOKEN = re.compile(
    r"""(?P<space>\s+)
      | (?P<comment>--[^\n]*)
      | (?P<block>/\*)
      | (?P<body>\$(?P<tag>[A-Za-z_]\w*|)\$.*?\$(?P=tag)\$)
      | (?P<string>[eE]'(?:[^'\\]|\\.|'')*'|(?:[bBxXnN]|[uU]&)?'(?:[^']|'')*')
      | (?P<name>"(?:[^"]|"")+")
      | (?P<word>[^\W\d][\w$]*|\d[\w.]*)
      | (?P<broken>['"]|\$(?:[A-Za-z_]\w*|)\$)
      | (?P<punct>::|.)
    """,
    re.VERBOSE | re.DOTALL,
)
_KINDS = ("space", "comment", "block", "body", "string", "name", "word", "broken", "punct")


def _block_end(text: str, start: int) -> int:
    """End of a comment that may hold other comments; -1 when it never closes."""
    depth, at = 0, start
    while (closes := text.find("*/", at)) >= 0:
        opens = text.find("/*", at, closes)
        depth, at = (depth + 1, opens + 2) if opens >= 0 else (depth - 1, closes + 2)
        if depth == 0:
            return at
    return -1


def _token_at(text: str, position: int) -> tuple[str, int]:
    """(kind, end) of what stands there: `space`, `comment`, `broken` for what never closes, or a kind of token."""
    found = _TOKEN.match(text, position)
    assert found is not None  # `punct` takes any character
    kind = next(k for k in _KINDS if found[k] is not None)
    if kind != "block":
        return kind, found.end()
    end = _block_end(text, position)
    return ("broken", found.end()) if end < 0 else ("comment", end)


def _arguments(text: str, start: int, end: int) -> Iterator[PgToken]:
    """The words of a psql command."""
    for word in text[start:end].replace("\\", " ").split():
        start = text.index(word, start) + len(word)
        yield PgToken("word", word, start - len(word), start)


def _after_rows(text: str, start: int) -> int:
    """The end of the line `\\.` that closes the rows of a `COPY`."""
    while (at := text.find("\n\\.", start)) >= 0:
        start = text.find("\n", at + 1)
        start = len(text) if start < 0 else start
        if not text[at + 3:start].strip():
            return start
    return len(text)


def split(text: str) -> Iterator[RawStatement]:
    """Statements in file order. A psql command (`\\connect x`) is a statement of its own; the rows
    after `COPY .. FROM stdin` and the part of a migration under a "down" marker are left out."""
    tokens: list[Token] = []
    position, down, depth = 0, False, 0

    def finish(broken: bool = False) -> Iterator[RawStatement]:
        nonlocal tokens, depth
        if (tokens or broken) and not down:
            yield RawStatement(tuple(tokens), broken)
        tokens, depth = [], 0

    while position < len(text):
        if text[position] == "\\" and not tokens:
            end = text.find("\n", position)
            end = len(text) if end < 0 else end
            tokens = [PgToken("punct", "\\", position, position + 1)]
            tokens += _arguments(text, position + 1, end)
            yield from finish()
            position = end
            continue
        kind, end = _token_at(text, position)
        shown = text[position:end]
        if kind == "comment" and (section := section_of(shown)):
            yield from finish()
            down = section == "down"
        if kind == "broken":
            tokens.append(PgToken("punct", shown, position, end))
            yield from finish(broken=True)
            return
        if kind == "punct" and shown == ";" and depth <= 0:
            words = [t.upper for t in tokens]
            copied = words[:1] == ["COPY"] and "STDIN" in words
            yield from finish()
            if copied:
                end = _after_rows(text, end)
        elif kind not in ("space", "comment"):
            depth += (shown == "(") - (shown == ")") if kind == "punct" else 0
            tokens.append(PgToken(kind, shown, position, end))
        position = end
    yield from finish()


def pieces(text: str) -> Iterator[Token]:
    """All tokens and comments of a text, whatever statement they are in, also behind a quote that never closes."""
    position = 0
    while position < len(text):
        kind, end = _token_at(text, position)
        if kind != "space":
            yield PgToken("punct" if kind == "broken" else kind, text[position:end], position, end)
        position = end
