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
from kagkit.domain.table_access import EITHER, READ, WRITE

if sqlglot.__version__ != PINNED:
    raise ImportError(f"sqlglot {PINNED} is required, found {sqlglot.__version__}")
logging.getLogger("sqlglot").setLevel(logging.CRITICAL)  # its warnings quote the statement

VERSION = f"4+{PINNED}"
HOLE = "anc_hole_"  # stands for a part of the text that is not a literal
_LOOKS = re.compile(
    r"\s*(?:select\b.+\bfrom\b|insert\s+(?:ignore\s+|or\s+\w+\s+)?into\b|replace\s+into\b|update\b.+\bset\b|delete\s+from\b"
    r"|with\b.+\bas\s*\(|truncate\s+table\b|merge\s+into\b.+\busing\b)",
    re.IGNORECASE | re.DOTALL,
)
_FIRST = re.compile(r"[\s(]*(select|with|insert|update|delete|replace|truncate|merge)\b", re.IGNORECASE)
_NO_TABLE = r"@|:|outfile\b|dumpfile\b"  # MySQL: what a SELECT may be put INTO without changing a table
_CHANGES = re.compile(rf"\b(?:insert|(?<!for\s)update|delete|merge|into\s++(?!{_NO_TABLE}))", re.IGNORECASE)
_INTO = re.compile(rf"[\s(]*select\b(?:(?!\bfrom\b|\binto\b).)*+into\s++(?!{_NO_TABLE})", re.IGNORECASE | re.DOTALL)
_BEFORE_A_TABLE = re.compile(r"\b(?:from|join|into|update|table|using)$", re.IGNORECASE)
_LITERAL = re.compile(r"'[^']*+'")
_PUT_ASIDE = re.compile(r"(?<!insert\s)\binto\s+(?:@\w+(?:\s*,\s*@\w+)*+|(?:outfile|dumpfile)\s+'[^']*+')", re.IGNORECASE)
UNREADABLE = "unreadable SQL"
Use = tuple[str, TableName]


@dataclass(frozen=True)
class SqlUse:
    uses: tuple[Use, ...] = ()
    unsure: str = ""  # why more tables than `uses` may be involved; "" when that is all
    missing: str = ""  # what is done to those tables, as far as the statement could be read

    def open_rel(self, text: str, given: str = EITHER) -> str:
        return self.missing or rel_of(text, given)


# What a value may follow; anywhere else a variable part can hold more of the statement.
_VALUE_AFTER = re.compile(r"(?:[=<>(,+\-*/%'\"]|\b(?:like|in|by|limit|offset|and|between|select|values?|is|not))\s*['\"%]*$", re.IGNORECASE)


def holes_are_values(text: str) -> bool:
    return all(_VALUE_AFTER.search(text[: m.start()]) for m in re.finditer(HOLE, text))


def looks_like_sql(text: str) -> bool:
    return _LOOKS.match(text) is not None


def rel_of(text: str, given: str = EITHER) -> str:
    """What a statement does to its table. `given` is what the call around it says; it counts where the text is silent."""
    word = _FIRST.match(text)
    if word is None:
        return given
    if word[1].lower() not in ("select", "with"):
        return WRITE
    plain = _LITERAL.sub("''", text)
    if word[1].lower() == "select":
        changes = _INTO.match(plain) is not None
    else:
        changes = given == WRITE or _CHANGES.search(plain) is not None or not holes_are_values(text)
    if not changes:
        return READ
    return WRITE if given == WRITE else EITHER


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
    if isinstance(statement, exp.Merge):
        return [statement.this] if isinstance(statement.this, exp.Table) else None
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
        if not listed and not any(t.alias_or_name in names for t in tables):
            return [statement.this]  # PostgreSQL: `DELETE FROM a USING b`; MySQL names `a` once more after USING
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
    given = re.sub(r"^\s*replace\s+into\b", "INSERT INTO", _PUT_ASIDE.sub(" ", text), flags=re.IGNORECASE)
    tail = re.search(rf"\s+{HOLE}\d*\s*$", given)
    if tail and not _BEFORE_A_TABLE.search(given[: tail.start()]) and not holes_are_values(given):  # `"... WHERE a = 1 " + more`: the start can still be read
        start = _read(given[: tail.start()], dialect)
        return start if start.unsure else SqlUse(start.uses, "a part of the statement from a variable", READ)  # what is written stands there
    try:
        parsed = [s for s in sqlglot.parse(given, read=dialect) if s is not None]
    except (SqlglotError, RecursionError):
        return SqlUse(unsure=UNREADABLE)
    uses: dict[Use, None] = {}
    unsure = ""
    missing: set[str] = set()
    for statement in parsed:
        if not isinstance(statement, (exp.Query, exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.TruncateTable)):
            unsure = "unsupported SQL"
            missing.add("")
            continue
        if isinstance(statement, (exp.Update, exp.Delete)) and (
            not isinstance(statement.this, exp.Table) or isinstance(statement, exp.Update) and not statement.expressions
        ):
            unsure = UNREADABLE  # "update the record" parses, but is no statement
            missing.add("")
            continue
        local = {c.alias for c in statement.find_all(exp.CTE)}
        recursive = any(w.args.get("recursive") for w in statement.find_all(exp.With))
        # `WITH a AS (SELECT * FROM a)` reads the real table inside and its own name outside.
        for cte in statement.find_all(exp.CTE):
            if not recursive and any(not t.db and t.name == cte.alias for t in cte.this.find_all(exp.Table)):
                unsure = "a WITH name hides a table"
                missing.add(READ)
        tables = [t for t in statement.find_all(exp.Table) if t.name and (t.db or t.name not in local)]
        written: list[exp.Table] = []
        for part in (statement, *(c.this for c in statement.find_all(exp.CTE))):  # PostgreSQL: `WITH a AS (DELETE ..)`
            inside = tables if part is statement else [t for t in tables if any(t is x for x in part.find_all(exp.Table))]
            changed = _written(part, inside)
            if changed is None:
                unsure = "which table is written"
                missing.add(EITHER)
            written += changed or []
        written += [i.this for i in statement.find_all(exp.Into) if isinstance(i.this, exp.Table)]  # `SELECT .. INTO new_table`
        listed = statement.args.get("tables") if isinstance(statement, exp.Delete) else None
        if isinstance(statement, exp.Delete) and written and not any(statement.this is x for x in written):
            listed = listed or [statement.this]  # MySQL: `DELETE FROM a USING a JOIN b`
        for table in tables:
            if any(table is x for x in listed or ()):
                continue  # the list of names to delete from; the tables themselves follow
            rel = WRITE if any(table is x for x in written) else READ
            if table.name.upper() == "ONLY" and table.alias:
                unsure = "FROM ONLY"  # PostgreSQL: the alias is the table
                missing.add(rel)
                continue
            if HOLE in table.name or HOLE in table.db:
                unsure = "table name from a variable"
                missing.add(rel)
                continue
            if HOLE in table.alias:
                unsure = "a part of the statement from a variable"
                missing.add(READ)
            uses[(rel, _name(table))] = None
    if parsed and not unsure and not holes_are_values(text):
        unsure = "a part of the statement from a variable"
        missing.add(READ)
    return SqlUse(tuple(uses), unsure if parsed else UNREADABLE, "" if "" in missing else missing.pop() if len(missing) == 1 else EITHER if missing else "")
