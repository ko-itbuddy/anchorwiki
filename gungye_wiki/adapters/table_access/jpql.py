"""Entities named by one JPQL or HQL query. `sqlglot` parses it, after the few forms that SQL does not have
are written as SQL has them; a query it cannot parse names nothing."""

from __future__ import annotations

from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from gungye_wiki.adapters.table_access.sql import before_open_end, edited, holes_are_values, tokens, words_of
from gungye_wiki.domain.table_access import CREATE, DELETE, EITHER, READ, UPDATE

_SQL = ""  # the dialect: `#` opens no comment in JPQL
_DOES = {"INSERT": CREATE, "UPDATE": UPDATE, "DELETE": DELETE, "SELECT": READ, "FROM": READ, "WITH": READ}


@dataclass(frozen=True)
class Jpql:
    rel: str  # what is done to the first name; the others are read
    word: str = ""  # of a statement that changes something
    names: tuple[str, ...] = ()  # an entity, or a path such as `o.items`
    aliases: tuple[tuple[str, str], ...] = ()  # in small letters -> what it stands for
    also_updates: bool = False  # INSERT .. ON CONFLICT DO UPDATE
    open_part: bool = False  # a variable holds more of the query than a value


def _as_sql(text: str) -> str:
    found = tokens(text, _SQL)
    words = words_of(found)
    changes: list[tuple[int, int, str]] = []

    def put(first: int, last: int, new: str = "") -> None:
        changes.append((found[first].start, found[last].end + 1, new))

    for i, word in enumerate(words):
        after = words[i + 1: i + 5]
        if word == "FETCH" and i and words[i - 1] == "JOIN":
            put(i, i)
        elif word == "?" and i + 1 < len(found) and found[i + 1].text.isdigit() and found[i + 1].start == found[i].end + 1:
            put(i + 1, i + 1)
        elif word == "DELETE" and i == 0 and after[:1] != ["FROM"]:
            put(i, i, "DELETE FROM")
        elif word == "NEW" and i and words[i - 1] in ("SELECT", "DISTINCT"):
            last = i + 1
            while words[last + 1: last + 2] == ["."]:
                last += 2
            if words[last + 1: last + 2] == ["("]:
                put(i, last, "made")
        elif word == "MEMBER":  # `x member of o.tags`
            put(i, i + 1 if after[:1] == ["OF"] else i, "=")
        elif word == "FUNCTION" and after[:1] == ["("]:
            put(i, i, "called")
        elif word == "{" and len(after) > 2 and after[0] in ("D", "T", "TS") and after[2] == "}":
            put(i, i + 1)
            put(i + 3, i + 3)
        elif word == "IN" and i and words[i - 1] == "," and after[:1] == ["("] and ")" in words[i:]:  # `from A a, in (a.items) i`
            put(i, i + 1)
            put(words.index(")", i), words.index(")", i))
        elif word == "TREAT" and after[:1] == ["("] and ")" in words[i:]:  # `treat(o.items as Special)`
            end = words.index(")", i)
            if "AS" in words[i:end]:
                put(i, i + 1)
                put(words.index("AS", i), end)
        elif word == "LIKE":  # Spring: `like %:name%`
            at = i + 1 + (after[:1] == ["%"])
            end = at + (2 if words[at: at + 1] == [":"] or words[at: at + 1] == ["?"] and words[at + 1: at + 2] != ["%"] else 1)
            if at > i + 1:
                put(i + 1, i + 1)
            if words[end: end + 1] == ["%"]:
                put(end, end)
    return edited(text, changes)


def _path(table: exp.Table) -> str:
    return ".".join(part.name for part in table.parts)


def read_jpql(text: str) -> Jpql:
    words = [w for w in words_of(tokens(text, _SQL)) if w != "("]
    given = _DOES.get(words[0], EITHER) if words else EITHER
    open_part = not holes_are_values(text, _SQL)
    known = before_open_end(text, _SQL)
    try:
        parsed = sqlglot.parse(_as_sql(known if known is not None else text))
    except (SqlglotError, RecursionError):
        parsed = []
    statement = parsed[0] if len(parsed) == 1 else None
    if not isinstance(statement, (exp.Query, exp.Insert, exp.Update, exp.Delete)):
        return Jpql(given, open_part=open_part)
    tables = [t for t in statement.find_all(exp.Table, bfs=False) if isinstance(t.this, exp.Identifier)]
    unnamed = any(not isinstance(t.this, exp.Identifier) for t in statement.find_all(exp.Table))
    rel, word, also = READ, "", False
    if not isinstance(statement, exp.Query):
        word = type(statement).__name__.upper()
        rel = _DOES[word]
        target = statement.this.this if isinstance(statement.this, exp.Schema) else statement.this
        if not any(t is target for t in tables):
            return Jpql(rel, word, open_part=open_part)
        tables = [target, *(t for t in tables if t is not target)]
        conflict = statement.args.get("conflict")
        also = conflict is not None and "UPDATE" in str(conflict.args.get("action")).upper()
    local = {c.alias for c in statement.find_all(exp.CTE)}
    tables = [t for t in tables if t.db or t.name not in local]
    return Jpql(rel, word, tuple(dict.fromkeys(map(_path, tables))), tuple((t.alias.lower(), _path(t)) for t in tables if t.alias),
                also, open_part or unnamed)
