"""Split a PostgreSQL script into statements and tokens, keeping line numbers. Standard library only."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from kagkit.adapters.ddl.mysql_lexer import _SECTION, RawStatement, Token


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
_COMMENT_MARK = re.compile(r"/\*|\*/")
_ARGUMENT = re.compile(r"[^\s\\]+")
_COPY_END = re.compile(r"^\\\.[ \t]*$", re.MULTILINE)


def _block_end(text: str, start: int) -> int:
    """End of a comment that may hold other comments; -1 when it never closes."""
    depth = 0
    for mark in _COMMENT_MARK.finditer(text, start):
        depth += 1 if mark.group() == "/*" else -1
        if depth == 0:
            return mark.end()
    return -1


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
            tokens += [PgToken("word", m.group(), m.start(), m.end()) for m in _ARGUMENT.finditer(text, position + 1, end)]
            yield from finish()
            position = end
            continue
        found = _TOKEN.match(text, position)
        assert found is not None  # `punct` takes any character
        end = found.end()
        kind = next(k for k in ("space", "comment", "block", "body", "string", "name", "word", "broken", "punct") if found[k] is not None)
        if kind == "block":
            end = _block_end(text, position)
            kind = "broken" if end < 0 else "comment"
        elif kind == "comment" and (section := _SECTION.match(found.group())):
            yield from finish()
            down = section.group(1).lower() == "down"
        if kind == "broken":
            tokens.append(PgToken("punct", found.group(), position, found.end()))
            yield from finish(broken=True)
            return
        if kind == "punct" and found.group() == ";" and depth <= 0:
            words = [t.upper for t in tokens]
            copied = words[:1] == ["COPY"] and "STDIN" in words
            yield from finish()
            if copied:
                last = _COPY_END.search(text, end)
                end = last.end() if last else len(text)
        elif kind not in ("space", "comment"):
            depth += (found.group() == "(") - (found.group() == ")") if kind == "punct" else 0
            tokens.append(PgToken(kind, found.group(), position, end))
        position = end
    yield from finish()


def blank(text: str) -> str:
    """The text without comments, strings and function bodies, for counting words independently."""
    return re.sub(r"\$([A-Za-z_]\w*|)\$.*?\$\1\$|'(?:[^']|'')*'|--[^\n]*|/\*.*?\*/", " ", text, flags=re.DOTALL)
