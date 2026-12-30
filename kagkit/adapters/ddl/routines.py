"""Read stored routines and static table access from SQL definition files."""

from __future__ import annotations

from collections.abc import Iterable

from kagkit.adapters.ddl import mysql_lexer, postgres_lexer
from kagkit.adapters.ddl.mysql_lexer import Token
from kagkit.domain.db_schema import MYSQL, Gap, Place, Statement, TableName


def _name(tokens: tuple[Token, ...], at: int) -> tuple[str, int]:
    if at >= len(tokens) or tokens[at].kind not in {"word", "name"}:
        return "", at
    parts = [tokens[at].value]
    while at + 2 < len(tokens) and tokens[at + 1].text == "." and tokens[at + 2].kind in {"word", "name"}:
        at += 2
        parts.append(tokens[at].value)
    return ".".join(parts), at + 1


def _access(tokens: tuple[Token, ...], lexer: Iterable[Token] = ()) -> set[str]:
    all_tokens = tuple(t for t in (*tokens, *lexer) if t.kind != "comment")
    result = set()
    for i, token in enumerate(all_tokens[:-1]):
        previous = all_tokens[i - 1].upper if i else ""
        if token.upper in {"FROM", "JOIN", "UPDATE"} or token.upper == "INTO" and previous in {"INSERT", "REPLACE"}:
            name, end = _name(all_tokens, i + 1)
            if name and (end == len(all_tokens) or all_tokens[end].text != "(" or token.upper == "INTO"):
                result.add(name)
    return result


def read_routines(source: str, path: str, data: str, dialect: str) -> tuple[Statement, ...]:
    lexer = mysql_lexer if dialect == MYSQL else postgres_lexer
    found = []
    for raw in lexer.split(data):
        tokens = tuple(t for t in raw.tokens if t.kind != "comment")
        if len(tokens) < 3 or tokens[0].upper != "CREATE":
            continue
        start = 3 if tuple(t.upper for t in tokens[1:3]) == ("OR", "REPLACE") else 1
        kind = tokens[start].upper if start < len(tokens) else ""
        if kind not in {"PROCEDURE", "FUNCTION", "TRIGGER"}:
            continue
        name, end = _name(tokens, start + 1)
        if not name:
            continue
        place = Place(path, data.count("\n", 0, tokens[0].start) + 1, data.count("\n", 0, tokens[-1].end) + 1, source)
        body = tuple(t for one in tokens[end:] if one.kind == "body" for t in postgres_lexer.pieces(one.value))
        target = ""
        calls = []
        if kind == "TRIGGER":
            at = next((i for i in range(end, len(tokens)) if tokens[i].upper == "ON"), len(tokens))
            target, _ = _name(tokens, at + 1)
            for i, token in enumerate(tokens[:-2]):
                if token.upper == "EXECUTE" and tokens[i + 1].upper in {"FUNCTION", "PROCEDURE"}:
                    if called := _name(tokens, i + 2)[0]:
                        calls.append(called)
        schema, _, table = target.rpartition(".")
        gaps = (Gap("routine-dynamic", place, kind, "확인하지 못함"),) if any(
            t.upper in {"EXECUTE", "PREPARE"} for t in (*tokens, *body)
        ) and kind != "TRIGGER" else ()
        found.append(Statement("routine", place, kind, TableName(schema, table) if table else None,
                               name=name, mentions=frozenset(_access(tokens[end:], body)), gaps=gaps, calls=tuple(calls)))
    return tuple(found)
