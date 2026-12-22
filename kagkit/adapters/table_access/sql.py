"""Tables named by one SQL statement. `sqlglot` parses; nothing here logs or repeats the SQL."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from kagkit.adapters.ddl.mysql_sqlglot import PINNED
from kagkit.domain.db_schema import TableName
from kagkit.domain.table_access import READ, WRITE

if sqlglot.__version__ != PINNED:
    raise ImportError(f"sqlglot {PINNED} is required, found {sqlglot.__version__}")
logging.getLogger("sqlglot").setLevel(logging.CRITICAL)  # its warnings quote the statement

VERSION = f"3+{PINNED}"
HOLE = "anc_hole_"  # stands for a part of the text that is not a literal
_LOOKS = re.compile(
    r"\s*(?:select\b.+\bfrom\b|insert\s+(?:ignore\s+|or\s+\w+\s+)?into\b|replace\s+into\b|update\b.+\bset\b|delete\s+from\b"
    r"|with\b.+\bas\s*\(|truncate\s+table\b)",
    re.IGNORECASE | re.DOTALL,
)
UNREADABLE = "unreadable SQL"
Use = tuple[str, TableName]


@dataclass(frozen=True)
class SqlUse:
    uses: tuple[Use, ...] = ()
    unsure: str = ""  # why more tables than `uses` may be involved; "" when that is all


# What a value may follow; anywhere else a variable part can hold more of the statement.
_VALUE_AFTER = re.compile(r"(?:[=<>(,+\-*/%'\"]|\b(?:like|in|by|limit|offset|and|between|select|values?|is|not))\s*['\"%]*$", re.IGNORECASE)


def holes_are_values(text: str) -> bool:
    return all(_VALUE_AFTER.search(text[: m.start()]) for m in re.finditer(HOLE, text))


def looks_like_sql(text: str) -> bool:
    return _LOOKS.match(text) is not None


def rel_of(text: str) -> str:
    """What the first word of a statement does to its table."""
    return READ if re.match(r"\s*(?:\(|select\b|with\b)", text, re.IGNORECASE) else WRITE


def hole(number: int) -> str:
    return f"{HOLE}{number}"


def _name(table: exp.Table) -> TableName:
    return TableName(table.db, table.name, folds=not getattr(table.this, "quoted", False))


def _written(statement: exp.Expression, tables: list[exp.Table]) -> list[exp.Table] | None:
    """The tables a data-changing statement writes; None when the text does not settle it."""
    if isinstance(statement, exp.Insert):
        target = statement.this.this if isinstance(statement.this, exp.Schema) else statement.this
        return [target] if isinstance(target, exp.Table) else None
    if isinstance(statement, exp.TruncateTable):
        return tables
    if isinstance(statement, exp.Update):
        if not statement.this.args.get("joins"):
            return [statement.this]
        names = {getattr(e.this, "table", "") for e in statement.expressions}
    elif isinstance(statement, exp.Delete):
        listed = statement.args.get("tables")
        if not listed and not statement.args.get("using"):
            return [statement.this]
        names = {t.name for t in listed or [statement.this]}
        tables = [t for t in tables if not any(t is x for x in listed or [statement.this])]
    else:
        return []
    found = [t for t in tables if t.alias_or_name in names]
    return found if names and len({t.alias_or_name for t in found}) == len(names) else None


def read_sql(text: str) -> SqlUse:
    """Every table of the statement, with what is done to it. The code does not say which server runs
    it: what MySQL does not accept (`key` as a column name) is read as PostgreSQL."""
    found = _read(text, "mysql")
    if found.unsure == UNREADABLE and (other := _read(text, "postgres")).unsure != UNREADABLE:
        return other
    return found


def _read(text: str, dialect: str) -> SqlUse:
    given = re.sub(r"^\s*replace\s+into\b", "INSERT INTO", text, flags=re.IGNORECASE)
    tail = re.search(rf"\s+{HOLE}\d*\s*$", given)
    if tail and not holes_are_values(given):  # `"... WHERE a = 1 " + more`: the start can still be read
        start = _read(given[: tail.start()], dialect)
        return SqlUse(start.uses, start.unsure or "a part of the statement from a variable")
    try:
        parsed = [s for s in sqlglot.parse(given, read=dialect) if s is not None]
    except (SqlglotError, RecursionError):
        return SqlUse(unsure=UNREADABLE)
    uses: dict[Use, None] = {}
    unsure = ""
    for statement in parsed:
        if not isinstance(statement, (exp.Query, exp.Insert, exp.Update, exp.Delete, exp.TruncateTable)):
            unsure = "unsupported SQL"
            continue
        if isinstance(statement, (exp.Update, exp.Delete)) and (
            not isinstance(statement.this, exp.Table) or isinstance(statement, exp.Update) and not statement.expressions
        ):
            unsure = UNREADABLE  # "update the record" parses, but is no statement
            continue
        local = {c.alias for c in statement.find_all(exp.CTE)}
        recursive = any(w.args.get("recursive") for w in statement.find_all(exp.With))
        # `WITH a AS (SELECT * FROM a)` reads the real table inside and its own name outside.
        for cte in statement.find_all(exp.CTE):
            if not recursive and any(not t.db and t.name == cte.alias for t in cte.this.find_all(exp.Table)):
                unsure = "a WITH name hides a table"
        tables = [t for t in statement.find_all(exp.Table) if t.name and (t.db or t.name not in local)]
        written = _written(statement, tables)
        if written is None:
            unsure, written = "which table is written", []
        listed = statement.args.get("tables") if isinstance(statement, exp.Delete) else None
        for table in tables:
            if any(table is x for x in listed or ()):
                continue  # the list of names to delete from; the tables themselves follow
            if table.name.upper() == "ONLY" and table.alias:
                unsure = "FROM ONLY"  # PostgreSQL: the alias is the table
                continue
            if HOLE in table.name or HOLE in table.db:
                unsure = "table name from a variable"
                continue
            if HOLE in table.alias:
                unsure = "a part of the statement from a variable"
            uses[(WRITE if any(table is x for x in written) else READ, _name(table))] = None
    if parsed and not unsure and not holes_are_values(text):
        unsure = "a part of the statement from a variable"
    return SqlUse(tuple(uses), unsure if parsed else UNREADABLE)
