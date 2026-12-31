"""Which function reads or writes which table, and why some of it stays unknown.

A reader reports the table name a statement uses. Which database that name belongs to is never in
the code, so `join` links a name only through a binding of the source to a database and schema.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from gungye_wiki.domain.node_id import new_id

if TYPE_CHECKING:  # names in annotations only; the schema readers are loaded by the commands that read a schema
    from gungye_wiki.domain.db_schema import TableKey, TableName
    from gungye_wiki.domain.value_use import ReadValues

READ, WRITE = "reads", "writes"  # `writes`: the code does not say which of the three it does
CREATE, UPDATE, DELETE = "creates", "updates", "deletes"
WRITES = frozenset({CREATE, UPDATE, DELETE, WRITE})
SOFT_DELETE = "soft delete"  # the framework marks the row as deleted: it stays in the table
# What a change of a row can be apart from a common change. Each has a list of its own in an answer.
MARKS, RESTORES, UNKNOWN_VALUE = "marks as deleted", "restores", "value not in the code"
CALL = "()"  # a value that a call gives: `now()`
EITHER = "reads or writes"  # a gap only: the code does not say which of the two
DEFAULT_BASE = "db:default"
# MongoDB: a collection has no definition file, and no binding leads to it.
MONGO_BASE = "mongo:default"

# Reason codes of the pack that the join and the readers use.
DYNAMIC = "table-dynamic"
VALUE_UNREAD = "value-unread"  # the statement uses the table of a followed column, and nobody could read what it does with that
NO_TABLE = "no-table"
UNBOUND = "base-unbound"
NOT_INDEXED = "target-not-indexed"
NO_SCHEMA = "base-ambiguous"


@dataclass(frozen=True)
class Spot:
    """A statement, and the definition it is in. The two may be in different files (a mapper
    file and its interface); `at_file` is empty when they are not."""

    file: str
    qualname: str  # empty: the file itself
    kind: str  # function | class
    lines: tuple[int, int]  # of the definition
    line: int
    line_end: int
    at_file: str = ""
    nameless: tuple[tuple[int, int], ...] = ()  # as in `RefFact`; when it is read to the end: only where nobody knows what runs them


@dataclass(frozen=True)
class NamedAt:
    """Where the code says which table a class stands for."""

    file: str
    line: int
    line_end: int
    by_default: str = ""  # the class, when it names no table and the framework's rule gives the name


@dataclass(frozen=True)
class Access:
    spot: Spot
    rel: str  # reads | creates | updates | deletes | writes
    table: TableName
    base: str = DEFAULT_BASE  # which connection of the application
    named: NamedAt | None = None  # None: the statement itself holds the name
    said: str = ""  # the word of the code: `REPLACE`, `save`, or SOFT_DELETE; for changes only
    why: str = ""  # why it is only `writes`, when the word alone would say more


@dataclass(frozen=True)
class Unsure:
    """A statement that uses a table the reader could not name."""

    spot: Spot
    rel: str  # reads | writes | reads or writes
    raw: str  # names only; never a source line or a literal value
    reason: str = DYNAMIC

    def __post_init__(self) -> None:
        object.__setattr__(self, "rel", direction(self.rel))


@dataclass(frozen=True)
class NamedTable:
    """A table that a class names, with the columns it names: enough to show it without its definition."""

    table: TableName
    at: NamedAt
    columns: tuple[tuple[str, int, int], ...] = ()  # name, first and last line in the same file
    base: str = DEFAULT_BASE  # MONGO_BASE: a collection


@dataclass(frozen=True)
class SqlAt:
    """An SQL text in the code. The text itself is not handed on: `values` answers for it."""

    spot: Spot
    base: str
    values: ReadValues


@dataclass
class TableUse:
    accesses: list[Access] = field(default_factory=list)
    unsure: list[Unsure] = field(default_factory=list)
    unread: dict[str, str] = field(default_factory=dict)  # file -> reason
    files: int = 0  # files that were read
    named: list[NamedTable] = field(default_factory=list)
    statements: list[SqlAt] = field(default_factory=list)
    broken: list[tuple[str, int, int]] = field(default_factory=list)


@dataclass(frozen=True)
class Target:
    """The database a source's connection is bound to."""

    groups: tuple[str, ...]
    schema: str
    exact: bool  # the binding passed review
    complete: bool  # everything that defines this database was read
    folds: bool = False  # PostgreSQL: a name written without quotes means its lower-case form


@dataclass(frozen=True)
class TableLink:
    access: Access
    table: TableKey
    exact: bool


@dataclass(frozen=True)
class AccessGap:
    spot: Spot
    reason: str
    rel: str  # reads | writes | reads or writes | binding
    raw: str = ""
    base: str = ""
    candidates: tuple[tuple[str, ...], ...] = ()  # (group, schema), (group, schema, table) or (group, schema, table, column)
    waits: int = 1


_MOMENT = r"(?:is_?)?(?:soft_?)?deleted_?(?:at|on|date|time)|(?:delete|del)_?at|date_?deleted"
_KEEPS_THE_DELETION = re.compile(rf"{_MOMENT}|(?:is_?)?(?:soft_?)?deleted(?:_?(?:flag|yn))?|(?:delete|del)_?(?:yn|flag)", re.IGNORECASE)
_CLEARED = frozenset("null none false 0 n no f".split())


def mark(values: Iterable[tuple[str, str | None]]) -> str:
    """What an update says of the column that keeps the deletion of a row: ` deleted_at`, ` deleted_at = NULL`, ` deleted_at = ?`.

    The value is the text of a literal, CALL, or None when the code does not say it here. Without such a column: empty.
    """
    for column, value in values:
        if _KEEPS_THE_DELETION.fullmatch(column):
            if value is None or value == CALL and not re.fullmatch(_MOMENT, column, re.IGNORECASE):
                return f" {column} = ?"
            return f" {column} = {value}" if value.lower() in _CLEARED else f" {column}"
    return ""


def apart(said: str) -> str:
    """MARKS, RESTORES or UNKNOWN_VALUE, by the word that stands with a change; empty for a common change."""
    if said == SOFT_DELETE:
        return MARKS
    if said in ("restore", "recover"):
        return RESTORES
    _, _, rest = said.partition(" ")
    column, given, value = rest.partition(" = ")
    if not _KEEPS_THE_DELETION.fullmatch(column):
        return ""
    return MARKS if not given else UNKNOWN_VALUE if value == "?" else RESTORES


UNKNOWN = "모름"
_IN_CODE = "code."  # start of the group of tables that only the code of one source names


@dataclass
class CodeTable:
    """A table whose definition was not seen. `among`: defined tables of this name, when there are several."""

    source: str
    ref: TableKey
    among: tuple[TableKey, ...] = ()
    places: list[NamedAt] = field(default_factory=list)
    columns: dict[str, NamedAt] = field(default_factory=dict)
    engine: str = ""  # set for what has no definition to look for: `MongoDB`, a collection


def is_code_row(row: Mapping[str, object]) -> bool:
    """A table or column of a `CodeTable`, or what ties the two."""
    starts = tuple(new_id(kind, _IN_CODE, "").rstrip("/") for kind in ("table", "column"))
    return str(row.get("id") or row.get("src")).startswith(starts)


@dataclass
class OwnTables:
    """What the names in the classes of one source stand for: the one defined table of that name,
    else a table that only the code shows. A collection is never a table, also not one of the same name."""

    refs: dict[TableName, TableKey] = field(default_factory=dict)
    collections: dict[str, TableKey] = field(default_factory=dict)
    shown: dict[TableKey, CodeTable] = field(default_factory=dict)

    def of(self, access: Access) -> TableKey | None:
        if access.base == MONGO_BASE:
            return self.collections.get(access.table.name)
        if access.base != DEFAULT_BASE and access.named is None:
            return None  # one of several connections: a name in a statement may belong to another one
        if access.table in self.refs:
            return self.refs[access.table]
        near = {k for t, k in self.refs.items() if t.name == access.table.name and not (t.schema and access.table.schema)}
        return near.pop() if len(near) == 1 else None


def code_table_key(source: str, table: TableName, group: str = "", schema: str = "") -> TableKey:
    return group or _IN_CODE + source, table.schema or schema or UNKNOWN, table.name


def own_tables(
    source: str, named: Sequence[NamedTable], tables: Collection[TableKey], *, group: str = "", default_schema: str = "",
) -> OwnTables:
    own = OwnTables()
    schemas: dict[str, set[str]] = {}
    for item in named:
        if item.base != MONGO_BASE:
            schemas.setdefault(item.table.name, set()).update({item.table.schema} - {""})
    for item in named:
        if item.base == MONGO_BASE:
            ref = own.collections[item.table.name] = (_IN_CODE + source, "mongodb", item.table.name)
            own.shown.setdefault(ref, CodeTable(source, ref, engine="MongoDB")).places.append(item.at)
            continue
        name, known = item.table.name, schemas[item.table.name]
        schema = item.table.schema or (next(iter(known)) if len(known) == 1 else default_schema)
        defined = tuple(sorted(k for k in tables if k[2] == name and schema in ("", k[1])))
        if len(defined) == 1:
            own.refs[item.table] = defined[0]
            continue
        ref = own.refs[item.table] = code_table_key(source, item.table, group, schema)
        table = own.shown.setdefault(ref, CodeTable(source, ref, defined))
        table.places.append(item.at)
        for column, line, line_end in item.columns:
            table.columns.setdefault(column, NamedAt(item.at.file, line, line_end))
    return own


def asks_for(gap_rel: str, rel: str) -> bool:
    """Whether a relation of this kind can be what an open place stands for."""
    return gap_rel == rel or gap_rel == EITHER and rel == READ or gap_rel in (WRITE, EITHER) and rel in WRITES


def says_the_same(one: str, other: str) -> bool:
    """Two relations between the same ends do not contradict each other: `writes` leaves open which change it is."""
    return one == other or {one, other} <= WRITES and WRITE in (one, other)


def direction(rel: str) -> str:
    """An open place says only whether something is read or changed there."""
    return WRITE if rel in WRITES else rel


def join(
    use: TableUse, targets: Mapping[str, Target], tables: Collection[TableKey], own: OwnTables | None = None,
    *, fallback: Target | None = None,
) -> tuple[list[TableLink], list[AccessGap]]:
    """Link each access to exactly one table; `targets` maps a connection to its database. Without
    a target, `own` tells what a name stands for; a defined table found that way is not certain."""
    links: list[TableLink] = []
    gaps = [AccessGap(u.spot, u.reason, u.rel, u.raw) for u in use.unsure]
    missing: dict[AccessGap, None] = {}  # an upsert creates and updates: that is one open place
    unbound: dict[str, list[Access]] = {}
    for access in use.accesses:
        target = targets.get(access.base)
        if target is None and fallback is not None and access.base == DEFAULT_BASE:
            ref = own.of(access) if own else None
            if ref is not None:
                links.append(TableLink(access, ref, ref in tables or bool(own and not own.shown[ref].among)))
                continue
            target = fallback
        if target is None:
            ref = own.of(access) if own else None
            shown = own.shown.get(ref) if own and ref else None
            if ref:
                links.append(TableLink(access, ref, shown is not None))
            if not ref or (shown and shown.among):
                unbound.setdefault(access.base, []).append(access)
            continue
        folds = target.folds and access.table.folds
        schema = (access.table.schema.lower() if folds else access.table.schema) or target.schema
        name = access.table.name.lower() if folds else access.table.name
        found = [k for k in tables if k[0] in target.groups and k[1:] == (schema, name)]
        if len(found) == 1:
            links.append(TableLink(access, found[0], target.exact))
            continue
        # The same name in another schema or in other letters is shown, never chosen.
        near = [k for k in tables if k[0] in target.groups and k[2].casefold() == access.table.name.casefold()]
        raw = f"{access.table.schema}.{access.table.name}".strip(".")
        # Without a schema nobody can say that the table is missing: a person must name the schema.
        reason = NO_SCHEMA if target.groups and not schema else NO_TABLE if target.complete else NOT_INDEXED
        missing[AccessGap(access.spot, reason, direction(access.rel), raw, candidates=tuple(sorted(near)))] = None
    gaps += missing
    for base, items in unbound.items():
        gaps.append(AccessGap(
            items[0].spot, UNBOUND, "binding", base=base, waits=len(items), candidates=_schemas_with(items, tables)))
    return links, gaps


def _schemas_with(items: Sequence[Access], tables: Collection[TableKey]) -> tuple[tuple[str, ...], ...]:
    """Schemas that hold every table named without a schema: a hint for whoever writes the binding."""
    names = {a.table.name for a in items if not a.table.schema}
    held: dict[tuple[str, str], set[str]] = {}
    for group, schema, name in tables:
        held.setdefault((group, schema), set()).add(name)
    return tuple(sorted(k for k, have in held.items() if names and names <= have))
