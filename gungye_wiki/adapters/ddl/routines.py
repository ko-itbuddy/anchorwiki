"""Read stored routines and static table access from SQL definition files."""

from __future__ import annotations

from bisect import bisect_right

from gungye_wiki.adapters.ddl import mysql_lexer, postgres_lexer
from gungye_wiki.adapters.ddl.mysql_lexer import Token
from gungye_wiki.domain.db_schema import MYSQL, Gap, Place, Statement, TableName


def _name(tokens: tuple[Token, ...], at: int) -> tuple[str, int]:
    if at >= len(tokens) or tokens[at].kind not in {"word", "name"}:
        return "", at
    parts = [tokens[at].value]
    while at + 2 < len(tokens) and tokens[at + 1].text == "." and tokens[at + 2].kind in {"word", "name"}:
        at += 2
        parts.append(tokens[at].value)
    return ".".join(parts), at + 1


def _word(tokens: tuple[Token, ...], at: int) -> str:
    if 0 <= at < len(tokens) and tokens[at].kind == "word":
        return tokens[at].upper
    return ""


def _access(tokens: tuple[Token, ...]) -> tuple[frozenset[str], frozenset[str], tuple[str, ...], bool]:
    reads: set[str] = set()
    writes: set[str] = set()
    calls = []
    dynamic = False
    for i in range(len(tokens)):
        word = _word(tokens, i)
        if word not in {"CALL", "PERFORM", "SELECT", "EXECUTE", "PREPARE", "UPDATE", "INTO", "FROM", "JOIN"}:
            continue
        following = _word(tokens, i + 1)
        if word == "PREPARE" or word == "EXECUTE" and following not in {"FUNCTION", "PROCEDURE"}:
            dynamic = True
            continue
        previous = _word(tokens, i - 1)
        at = i + 2 if following == "ONLY" else i + 1
        if word == "EXECUTE":
            at = i + 2
        name, end = _name(tokens, at)
        invocation = end < len(tokens) and tokens[end].text == "("
        if not name:
            continue
        if word in {"CALL", "PERFORM", "SELECT", "EXECUTE"} and invocation:
            calls.append(name)
        if word == "UPDATE" and previous not in {"FOR", "KEY"} or (
            word == "INTO" and previous in {"INSERT", "REPLACE", "MERGE"}
            or word == "FROM" and previous == "DELETE"
        ):
            writes.add(name)
        elif word in {"FROM", "JOIN"}:
            if invocation:
                calls.append(name)
            else:
                reads.add(name)
    return frozenset(reads), frozenset(writes), tuple(dict.fromkeys(calls)), dynamic


def _routine(
    source: str, path: str, tokens: tuple[Token, ...], newlines: list[int], dialect: str,
) -> Statement | None:
    if len(tokens) < 3 or _word(tokens, 0) != "CREATE":
        return None
    start = 3 if (_word(tokens, 1), _word(tokens, 2)) == ("OR", "REPLACE") else 1
    kind = _word(tokens, start)
    if kind not in {"PROCEDURE", "FUNCTION", "TRIGGER"}:
        return None
    name, end = _name(tokens, start + 1)
    if not name:
        return None
    place = Place(path, bisect_right(newlines, tokens[0].start) + 1,
                  bisect_right(newlines, tokens[-1].end - 1) + 1, source)
    table = None
    timing = ""
    if kind == "TRIGGER":
        on = next((i for i in range(end, len(tokens)) if _word(tokens, i) == "ON"), len(tokens))
        target, after = _name(tokens, on + 1)
        if not target:
            return None
        schema, _, name_of_table = target.rpartition(".")
        table = TableName(schema, name_of_table)
        timing = _word(tokens, end)
        if timing == "INSTEAD" and _word(tokens, end + 1) == "OF":
            timing = "INSTEAD OF"
        end = after
    bodies = [piece for token in tokens[end:] if token.kind == "body"
              for piece in postgres_lexer.pieces(token.value) if piece.kind != "comment"]
    reads, writes, calls, dynamic = _access(tuple(bodies) if bodies else tokens[end:])
    gaps = (Gap("routine-dynamic", place, kind, "확인하지 못함"),) if dynamic else ()
    return Statement("routine", place, kind, table, name=name, mentions=reads | writes, gaps=gaps,
                     calls=calls, reads=reads, writes=writes, timing=timing, dialect=dialect)


def read_routines(source: str, path: str, data: str, dialect: str) -> tuple[Statement, ...]:
    lexer = mysql_lexer if dialect == MYSQL else postgres_lexer
    newlines = [index for index, char in enumerate(data) if char == "\n"]
    found = []
    for raw in lexer.split(data):
        tokens = tuple(t for t in raw.tokens if t.kind != "comment")
        if routine := _routine(source, path, tokens, newlines, dialect):
            found.append(routine)
    return tuple(found)
