"""Database structure read from definition files: database -> schema -> table -> column.

A reader turns each statement into one change; `Catalog.apply` replays the changes in order.
A change that cannot be applied, and every statement that could not be read, becomes a gap.
A table touched by such a statement is marked `incomplete`. Nothing here holds data values:
defaults are only known to exist, and an enum keeps the number of its values.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace

from gungye_wiki.domain.node_id import new_id

TableKey = tuple[str, str, str]  # (database group, schema, table)
MYSQL, POSTGRES = "mysql", "postgres"


@dataclass(frozen=True)
class Place:
    file: str
    line: int
    line_end: int
    source: str = ""


@dataclass(frozen=True)
class Gap:
    reason: str
    place: Place
    kind: str = ""  # leading words of the statement, e.g. "ALTER TABLE"
    detail: str = ""  # names only; never a source line


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    place: Place
    nullable: bool | None = True  # None: left to a server setting (a bare TIMESTAMP)
    has_default: bool = False
    auto_increment: bool = False
    generated: bool = False
    comment: str = ""
    charset: str = ""
    collation: str = ""


@dataclass(frozen=True)
class Key:
    kind: str  # primary | unique | index | fulltext | spatial
    name: str
    columns: tuple[str, ...]
    place: Place
    has_expression: bool = False  # an indexed expression is not listed in `columns`
    implicit: bool = False  # made by the server to support a foreign key


@dataclass(frozen=True)
class ForeignKey:
    name: str
    columns: tuple[str, ...]
    ref_schema: str  # empty: the schema of the table that owns the key
    ref_table: str
    ref_columns: tuple[str, ...]
    place: Place
    index_name: str = ""


@dataclass
class Table:
    group: str
    schema: str
    name: str
    place: Place
    columns: list[Column] = field(default_factory=list)
    keys: list[Key] = field(default_factory=list)
    foreign_keys: list[ForeignKey] = field(default_factory=list)
    options: dict[str, str] = field(default_factory=dict)  # engine, charset, collation, comment
    changed_at: list[Place] = field(default_factory=list)
    incomplete: bool = False  # a statement about this table could not be read or applied
    dialect: str = MYSQL

    @property
    def key(self) -> TableKey:
        return (self.group, self.schema, self.name)

    @property
    def id(self) -> str:
        return table_id(self.key)

    def column_id(self, column: str) -> str:
        return new_id("column", self.group, f"{self.schema}/{self.name}", column)

    def column(self, name: str) -> Column | None:
        return next((c for c in self.columns if _same(c.name, name)), None)


# --- changes: what one statement does -----------------------------------------------------


@dataclass(frozen=True)
class TableName:
    schema: str  # empty when the statement does not say it
    name: str
    folds: bool = field(default=False, compare=False)  # written without quotes: PostgreSQL reads it in lower case


@dataclass(frozen=True)
class AddColumn:
    column: Column
    after: str | None = None  # "" = first, None = last
    if_missing: bool = False
    keys: tuple[AddKey | AddForeignKey, ...] = ()  # added only together with the column


@dataclass(frozen=True)
class ChangeColumn:
    old: str
    column: Column
    after: str | None = None


@dataclass(frozen=True)
class RenameColumn:
    old: str
    new: str


@dataclass(frozen=True)
class DropColumn:
    name: str
    if_exists: bool = False


@dataclass(frozen=True)
class ColumnFacts:
    """New values for some fields of a column."""

    name: str
    facts: Mapping[str, object]


@dataclass(frozen=True)
class ColumnDefault:
    name: str
    has_default: bool


@dataclass(frozen=True)
class AddKey:
    key: Key
    if_missing: bool = False


@dataclass(frozen=True)
class DropKey:
    name: str  # "PRIMARY" for the primary key


@dataclass(frozen=True)
class RenameKey:
    old: str
    new: str


@dataclass(frozen=True)
class AddForeignKey:
    key: ForeignKey


@dataclass(frozen=True)
class DropForeignKey:
    name: str


@dataclass(frozen=True)
class DropConstraint:
    name: str
    if_exists: bool = False


@dataclass(frozen=True)
class RenameConstraint:
    old: str
    new: str


@dataclass(frozen=True)
class CopyColumns:
    """PostgreSQL `LIKE t INCLUDING ..` among the columns."""

    table: TableName
    included: frozenset[str]


@dataclass(frozen=True)
class Inherit:
    """The table takes the columns of another one, now and later; a partition also its keys."""

    table: TableName
    partition: bool
    ends: bool = False
    child: bool = False  # `table` is the child, and the changed table the parent


@dataclass(frozen=True)
class SetOptions:
    options: Mapping[str, str]


@dataclass(frozen=True)
class ConvertCharset:
    """Every text column takes the new character set (the server may widen TEXT types)."""

    options: Mapping[str, str]


@dataclass(frozen=True)
class RenameTo:
    table: TableName


Action = (
    AddColumn
    | ChangeColumn
    | RenameColumn
    | DropColumn
    | ColumnDefault
    | AddKey
    | DropKey
    | RenameKey
    | AddForeignKey
    | DropForeignKey
    | DropConstraint
    | SetOptions
    | ConvertCharset
    | RenameTo
    | ColumnFacts
    | RenameConstraint
    | CopyColumns
    | Inherit
)


@dataclass(frozen=True)
class Statement:
    """One change. `action`: create | like | alter | drop | rename | use | create-schema |
    drop-schema | skipped | unread, and for PostgreSQL drop-index | rename-index | view | defines | calls."""

    action: str
    place: Place
    kind: str = ""
    table: TableName | None = None
    target: TableName | None = None  # the template of `like`, the new name of `rename`
    changes: tuple[Action, ...] = ()
    name: str = ""  # schema of use / create-schema / drop-schema
    if_exists: bool = False  # IF EXISTS / IF NOT EXISTS
    gaps: tuple[Gap, ...] = ()  # parts of this statement that could not be read
    mentions: frozenset[str] = frozenset()  # words of a statement that builds DDL at run time
    dialect: str = MYSQL
    path: tuple[str, ...] = ()  # PostgreSQL search_path of `use`; empty: back to the default
    only: bool = False  # ALTER TABLE ONLY: not the tables that inherit from it
    calls: tuple[str, ...] = ()  # functions that `calls` runs, or that `defines` runs inside
    reads: frozenset[str] = frozenset()
    writes: frozenset[str] = frozenset()
    timing: str = ""
    routine_schema: str = ""


@dataclass(frozen=True)
class SourceDdl:
    source: str
    group: str
    schema: str = ""  # used when a statement names no schema and no USE came before it
    statements: tuple[tuple[str, tuple[Statement, ...]], ...] = ()  # (file, statements) in order


@dataclass(frozen=True)
class Reference:
    """A confirmed foreign key column pair."""

    src: str
    dst: str
    name: str
    place: Place


def _same(a: str, b: str) -> bool:
    return a.casefold() == b.casefold()  # MySQL column and index names ignore case


def _swap(names: tuple[str, ...], old: str, new: str) -> tuple[str, ...]:
    return tuple(new if _same(n, old) else n for n in names)


def _covers(key: Key, columns: tuple[str, ...]) -> bool:
    first = [c.casefold() for c in key.columns[: len(columns)]]
    usable = key.kind in ("primary", "unique", "index") and not key.has_expression
    return usable and first == [c.casefold() for c in columns]


def _free_name(base: str, used: list[str]) -> str:
    taken, name, number = {u.casefold() for u in used}, base, 2
    while name.casefold() in taken:
        name, number = f"{base}_{number}", number + 1
    return name


def postgres_name(table: str, columns: tuple[str, ...], label: str, taken: Collection[str]) -> str:
    """The name PostgreSQL gives a constraint or an index without one: at most 63 bytes, the longer
    part cut first, and a number when it is taken."""
    first, number = table.encode("utf-8"), 0
    while True:
        end = f"_{label}{number or ''}"
        one, two = first, "_".join(columns).encode("utf-8")[:63]
        room = 63 - len(end) - bool(two)
        while len(one) + len(two) > room:
            if len(one) > len(two):
                one = one[:-1]
            else:
                two = two[:-1]
        name = "_".join(p.decode("utf-8", "ignore") for p in (one, two) if p) + end
        if name not in taken:
            return name
        number += 1


class _Refused(Exception):
    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(reason)
        self.reason, self.detail = reason, detail


class Catalog:
    def __init__(self) -> None:
        self.schemas: dict[tuple[str, str], Place] = {}
        self.tables: dict[TableKey, Table] = {}
        self.gaps: list[Gap] = []
        self.skipped: dict[str, int] = {}
        self._path: tuple[str, ...] = ()  # schemas to look in for a name without one
        self._views: set[TableKey] = set()
        self._changing: set[tuple[str, str]] = set()  # (group, function that changes tables)
        self._inherited: list[tuple[Table, Table, bool]] = []  # (child, parent, is a partition)

    # replay

    def apply(self, ddl: SourceDdl) -> None:
        for _, statements in ddl.statements:
            current = ddl.schema  # a USE lasts until the end of its own file
            path: tuple[str, ...] = (ddl.schema,) if ddl.schema else ("public",)
            called: dict[str, list[Statement]] = {}
            for statement in statements:
                self.gaps.extend(statement.gaps)
                if statement.action == "use":
                    current = statement.name
                    path = statement.path or ((ddl.schema,) if ddl.schema else ("public",))
                    continue
                if statement.dialect == POSTGRES:
                    current, self._path = path[0], path
                else:
                    self._path = ()
                if statement.action in ("defines", "calls"):
                    self._function(ddl.group, statement, called)
                    continue
                if statement.action == "skipped":
                    self.skipped[statement.kind] = self.skipped.get(statement.kind, 0) + 1
                    continue
                try:
                    self._apply(ddl.group, current, statement)
                except _Refused as refused:
                    self._gap(refused.reason, statement, refused.detail)
            for name, items in called.items():
                self._gap("dynamic-ddl", items[0], f"{name}: {len(items)} calls")

    def _function(self, group: str, s: Statement, called: dict[str, list[Statement]]) -> None:
        """A function that changes tables, or a call of one: what it changes is not known."""
        changing = [c for c in s.calls if (group, c) in self._changing]
        if s.action == "defines":
            if changing or not s.calls:
                self._changing.add((group, s.name.lower()))
            return
        for name in changing:
            called.setdefault(name, []).append(s)
        if changing:
            words = s.mentions | {m.lower() for m in s.mentions}
            for table in self.tables.values():
                table.incomplete = table.incomplete or (table.group == group and table.name in words)
        else:
            self.skipped[s.kind] = self.skipped.get(s.kind, 0) + 1

    def _gap(self, reason: str, statement: Statement, detail: str) -> None:
        self.gaps.append(Gap(reason, statement.place, statement.kind, detail))

    def _key(self, group: str, current: str, name: TableName) -> TableKey:
        schema = name.schema or current
        if not name.schema and (group, schema, name.name) not in self.tables:
            schema = next((p for p in self._path if (group, p, name.name) in self.tables), schema)
        if not schema:
            raise _Refused("schema-unknown", name.name)
        if "/" in schema or "/" in name.name:
            raise _Refused("unsupported-name", name.name)
        return (group, schema, name.name)

    def _apply(self, group: str, current: str, s: Statement) -> None:
        if s.action == "create-schema":
            self.schemas.setdefault((group, s.name), s.place)
            return
        if s.action == "drop-schema":
            self.schemas.pop((group, s.name), None)
            for key in [k for k in self.tables if k[:2] == (group, s.name)]:
                self._remove(self.tables[key], s.dialect)
            return
        if s.action in ("drop-index", "rename-index"):
            return self._named_index(group, current, s)
        if s.table is None:  # its gap is already recorded
            for named in self.tables.values():
                if named.group == group and named.name in s.mentions:
                    named.incomplete = True
            return
        key = self._key(group, current, s.table)
        if s.action in ("create", "view") and not s.table.schema and s.dialect == POSTGRES:
            key = (group, current, s.table.name)  # made in the first schema, wherever else the name exists
        table = self.tables.get(key)
        if s.action == "view":
            self._views.add(key)
            return
        if s.action in ("create", "like"):
            if table is not None:
                if not s.if_exists:
                    table.incomplete = True
                    if s.action == "create" and table.place.source != s.place.source:
                        table.changed_at.append(s.place)
                    detail = self._duplicate_columns(table, s) if s.action == "create" else s.table.name
                    raise _Refused("duplicate-table", detail)
                return
            template = None
            if s.action == "like":
                assert s.target is not None
                template = self.tables.get(self._key(group, current, s.target))
            created = Table(*key, s.place, incomplete=bool(s.gaps), dialect=s.dialect)
            self.tables[key] = created
            if template is not None:  # CREATE TABLE ... LIKE copies no foreign keys
                created.columns = [replace(c, place=s.place) for c in template.columns]
                created.keys = [replace(k, place=s.place) for k in template.keys]
                created.options = dict(template.options)
                created.incomplete = template.incomplete
            elif s.action == "like":
                created.incomplete = True
                raise _Refused("unknown-table", s.target.name if s.target else "")
            self._change(created, s, current)
            return
        if table is None:
            if s.action == "unread" or s.if_exists or key in self._views:
                return
            if s.dialect == POSTGRES and s.action == "alter" and not s.changes:
                return  # e.g. the owner of a sequence
            raise _Refused("unknown-table", s.table.name)
        if s.action == "unread":
            table.incomplete = True
            return
        if s.action == "drop":
            self._remove(table, s.dialect)
            return
        if s.action == "rename":
            assert s.target is not None
            self._rename(table, self._key(group, current, s.target))
            table.changed_at.append(s.place)
            return
        table.changed_at.append(s.place)
        table.incomplete = table.incomplete or bool(s.gaps)
        self._change(table, s, current)

    def _duplicate_columns(self, table: Table, statement: Statement) -> str:
        """Keep the first definition of each column. Never replay keys or options of a refused CREATE."""
        known = {c.name.casefold(): c for c in table.columns}
        incoming: set[str] = set()
        added, different = [], []
        for action in statement.changes:
            if not isinstance(action, AddColumn):
                continue
            column = replace(action.column, place=statement.place)
            key = column.name.casefold()
            incoming.add(key)
            old = known.get(key)
            if old is None:
                known[key] = column
                table.columns.append(column)
                added.append(column.name)
            elif replace(column, name=old.name, place=old.place) != old:
                different.append(column.name)
                if column.type.casefold() != old.type.casefold():
                    first = old.place
                    self._gap(
                        "column-type-mismatch", statement,
                        f"{table.name}.{column.name}: {old.type} ({first.source}/{first.file}:{first.line}) vs {column.type}",
                    )
        different.extend(c.name for key, c in known.items() if key not in incoming)
        detail = table.name
        if added:
            detail += f"; added: {', '.join(added)}"
        if different:
            detail += f"; differing: {', '.join(different)}"
        return detail

    def _change(self, table: Table, s: Statement, current: str) -> None:
        for action in s.changes:
            try:
                passed_on = self._for_children(table, action) if self._inherited and not s.only else []
                self._one(table, action, current, s.place)
                for child, own in passed_on:
                    self._change(child, replace(s, changes=(own,)), current)
            except _Refused as refused:
                table.incomplete = True
                self._gap(refused.reason, s, f"{table.name}: {refused.detail}")

    # PostgreSQL: tables that depend on another one

    def _remove(self, table: Table, dialect: str) -> None:
        self.tables.pop((table.group, table.schema, table.name), None)
        if dialect != POSTGRES:
            return
        # The server refuses unless what depends on the table goes too.
        for other, _, foreign in list(self._pointing_at(table)):
            other.foreign_keys = [f for f in other.foreign_keys if f is not foreign]
        children = [c for c, parent, _ in self._inherited if parent is table]
        self._inherited = [i for i in self._inherited if table not in (i[0], i[1])]
        for child in children:
            self._remove(child, dialect)

    def _named_index(self, group: str, current: str, s: Statement) -> None:
        """An index is named by itself, without its table."""
        assert s.target is not None
        schemas = (s.target.schema,) if s.target.schema else self._path or (current,)
        for table in self.tables.values():
            if table.group != group or table.schema not in schemas:
                continue
            found = next((k for k in table.keys if k.name == s.target.name and k.kind != "check"), None)
            if found is None:
                continue
            for child, partition in self._children(table):
                if partition and s.action == "drop-index":
                    child.keys = [k for k in child.keys if (k.kind, k.columns, k.implicit) != (found.kind, found.columns, True)]
            self._drop(table, "keys", found.name, s.name if s.action == "rename-index" else None)
            table.changed_at.append(s.place)
            return
        if not s.if_exists and not any(t.incomplete for t in self.tables.values() if t.group == group) and not self._views:
            raise _Refused("unknown-key", s.target.name)

    def _children(self, table: Table) -> list[tuple[Table, bool]]:
        return [(child, partition) for child, parent, partition in self._inherited if parent is table]

    def _for_children(self, table: Table, action: Action) -> list[tuple[Table, Action]]:
        """The same change for the tables that inherit from this one."""
        found: list[tuple[Table, Action]] = []
        for child, partition in self._children(table):
            match action:
                case AddColumn(column):
                    if child.column(column.name) is None and not (action.if_missing and table.column(column.name)):
                        found.append((child, AddColumn(column)))
                case RenameColumn(old) | DropColumn(old) | ColumnDefault(old):
                    if child.column(old) is not None:
                        found.append((child, action))
                case ColumnFacts(name, facts):
                    if child.column(name) is not None and "comment" not in facts:
                        found.append((child, action))
                case AddKey(key) if partition and key.kind != "check":
                    found.append((child, AddKey(replace(key, name="", implicit=True))))
                case AddForeignKey() if partition:
                    found.append((child, action))
                case DropConstraint(name) if partition:
                    gone = next((k for k in table.keys if k.name == name), None)
                    own = next((k for k in child.keys if gone and k.implicit and (k.kind, k.columns) == (gone.kind, gone.columns)), None)
                    found.append((child, DropConstraint(own.name if own is not None else name, True)))
        return found

    def _inherit(self, table: Table, action: Inherit, current: str, place: Place) -> None:
        other = self.tables.get(self._key(table.group, current, action.table))
        if other is None:
            raise _Refused("unknown-table", action.table.name)
        child, parent = (other, table) if action.child else (table, other)
        self._inherited = [i for i in self._inherited if not (i[0] is child and i[1] is parent)]
        if action.ends:
            return
        self._inherited.append((child, parent, action.partition))
        self._copy(child, parent, place, frozenset({"DEFAULTS"} | ({"INDEXES"} if action.partition else set())))
        if action.partition:
            have = [(f.columns, f.ref_table) for f in child.foreign_keys]
            child.foreign_keys += [replace(f, place=place) for f in parent.foreign_keys if (f.columns, f.ref_table) not in have]

    @staticmethod
    def _taken(tables: Iterable[Table], schema: str) -> set[str]:
        found: set[str] = set()
        for table in tables:
            if table.schema == schema:
                found |= {table.name, *(k.name for k in table.keys), *(f.name for f in table.foreign_keys)}
        return found

    def _copy(self, table: Table, source: Table, place: Place, included: frozenset[str]) -> None:
        whole = "ALL" in included
        table.incomplete = table.incomplete or source.incomplete
        for column in source.columns:
            if table.column(column.name) is not None:
                continue
            table.columns.append(replace(
                column, place=place,
                has_default=column.has_default and (whole or "DEFAULTS" in included),
                auto_increment=column.auto_increment and (whole or "IDENTITY" in included or column.type.endswith("serial")),
                generated=column.generated and (whole or bool({"GENERATED", "DEFAULTS"} & included)),
                comment=column.comment if whole or "COMMENTS" in included else ""))
        if whole or "INDEXES" in included:
            for key in source.keys:
                if key.kind != "check" and not any((k.kind, k.columns) == (key.kind, key.columns) for k in table.keys):
                    self._add_key(table, replace(key, name="", place=place, implicit=True))

    # one action

    def _one(self, table: Table, action: Action, current: str, place: Place) -> None:
        postgres = table.dialect == POSTGRES
        match action:
            case AddColumn():
                self._add_column(table, action, current, place)
            case ChangeColumn(old, column, after):
                index = self._index(table, old)
                if index is None:
                    return self._place(table, column, after, len(table.columns))
                if not _same(old, column.name) and table.column(column.name) is not None:
                    raise _Refused("duplicate-column", column.name)
                table.columns.pop(index)
                self._place(table, column, after, index)
                self._renamed_column(table, old, column.name)
            case RenameColumn(old, new):
                index = self._index(table, old)
                if index is not None:
                    if not _same(old, new) and table.column(new) is not None:
                        raise _Refused("duplicate-column", new)
                    table.columns[index] = replace(table.columns[index], name=new)
                self._renamed_column(table, old, new)
            case DropColumn():
                self._drop_column(table, action)
            case ColumnDefault() | ColumnFacts():
                index = self._index(table, action.name)
                if index is not None:
                    facts = action.facts if isinstance(action, ColumnFacts) else {"has_default": action.has_default}
                    table.columns[index] = replace(table.columns[index], **facts)  # type: ignore[arg-type]
            case AddKey(key):
                if not (action.if_missing and key.name and any(k.name == key.name for k in table.keys)):
                    self._add_key(table, key)
            case DropKey(name):
                self._drop(table, "keys", name)
            case RenameKey(old, new):
                self._drop(table, "keys", old, new)
            case AddForeignKey(foreign):
                if postgres:
                    self._add_postgres_reference(table, foreign, current)
                else:
                    self._add_foreign_key(table, foreign)
            case DropForeignKey(name):
                self._drop(table, "foreign_keys", name)
            case DropConstraint(name):
                where = "foreign_keys" if any(_same(f.name, name) for f in table.foreign_keys) else "keys"
                if action.if_exists and not any(_same(k.name, name) for k in getattr(table, where)):
                    return
                gone = next((k for k in table.keys if k.name == name), None) if postgres and where == "keys" else None
                self._drop(table, where, name)
                if gone is not None and gone.kind in ("primary", "unique"):
                    self._drop_references_to(table, gone)
            case RenameConstraint(old, new):
                self._drop(table, "foreign_keys" if any(f.name == old for f in table.foreign_keys) else "keys", old, new)
            case CopyColumns(name, included):
                source = self.tables.get(self._key(table.group, current, name))
                if source is None:
                    raise _Refused("unknown-table", name.name)
                self._copy(table, source, place, included)
            case Inherit():
                self._inherit(table, action, current, place)
            case SetOptions(options):
                self._set_options(table, options)
            case ConvertCharset(options):
                self._set_options(table, options)
                table.columns = [replace(c, charset="", collation="") for c in table.columns]
            case RenameTo(name):
                if postgres:
                    self._rename(table, (table.group, name.schema or table.schema, name.name or table.name))
                else:
                    self._rename(table, self._key(table.group, current, name))

    def _add_column(self, table: Table, action: AddColumn, current: str, place: Place) -> None:
        column, after = action.column, action.after
        if table.column(column.name) is not None:
            if action.if_missing:
                return
            known = next((i for i, c in enumerate(table.columns) if c.name == column.name), None)
            if known is not None and any(child is table for child, _, _ in self._inherited):
                above = table.columns[known]  # its own words for a column it also inherits
                table.columns[known] = replace(
                    column, nullable=bool(column.nullable and above.nullable), has_default=column.has_default or above.has_default)
                return
            raise _Refused("duplicate-column", column.name)
        self._place(table, column, after, len(table.columns))
        for more in action.keys:
            self._one(table, more, current, place)

    def _drop_column(self, table: Table, action: DropColumn) -> None:
        name = action.name
        if action.if_exists and table.column(name) is None:
            return
        index = self._index(table, name)
        if index is not None:
            table.columns.pop(index)
        if table.dialect == POSTGRES:  # whatever uses the column goes with it
            table.keys = [k for k in table.keys if name not in k.columns]
            table.foreign_keys = [f for f in table.foreign_keys if name not in f.columns]
            for other, _, foreign in list(self._pointing_at(table)):
                if name in foreign.ref_columns:
                    other.foreign_keys = [f for f in other.foreign_keys if f is not foreign]
            return
        kept = []
        for key in table.keys:
            left = tuple(c for c in key.columns if not _same(c, name))
            if left or key.has_expression:
                kept.append(replace(key, columns=left))
        table.keys = kept

    def _drop_references_to(self, table: Table, gone: Key) -> None:
        """Foreign keys rest on a unique key; the server refuses to drop it unless they go too."""
        wanted = set(gone.columns)
        if any(k.kind in ("primary", "unique") and set(k.columns) == wanted for k in table.keys):
            return
        for other, _, foreign in list(self._pointing_at(table)):
            if set(foreign.ref_columns) == wanted:
                other.foreign_keys = [f for f in other.foreign_keys if f is not foreign]

    def _add_postgres_reference(self, table: Table, foreign: ForeignKey, current: str) -> None:
        for name in foreign.columns:
            self._index(table, name)
        if foreign.name and any(foreign.name in (k.name for k in items) for items in (table.keys, table.foreign_keys)):
            raise _Refused("duplicate-key", foreign.name)
        try:
            _, schema, target_name = self._key(table.group, current, TableName(foreign.ref_schema, foreign.ref_table))
        except _Refused:
            schema, target_name = "", foreign.ref_table  # stays without a target
        target = self.tables.get((table.group, schema, target_name))
        columns = foreign.ref_columns
        if not columns and target is not None:  # it means the primary key
            columns = next((k.columns for k in target.keys if k.kind == "primary"), ())
        name = foreign.name or postgres_name(table.name, foreign.columns, "fkey", self._taken(self.tables.values(), table.schema))
        table.foreign_keys.append(replace(foreign, name=name, ref_schema=schema, ref_columns=columns))

    @staticmethod
    def _set_options(table: Table, options: Mapping[str, str]) -> None:
        if "charset" in options:
            table.options.pop("collation", None)  # back to the default of the new set
        table.options.update(options)

    # MySQL names unnamed keys by a documented rule, and later statements use those names.

    def _add_key(self, table: Table, key: Key) -> None:
        if table.dialect == POSTGRES:
            return self._add_postgres_key(table, key)
        self._add_mysql_key(table, key)

    def _add_postgres_key(self, table: Table, key: Key) -> None:
        for name in key.columns:
            index = self._index(table, name)
            if key.kind == "primary" and index is not None:
                table.columns[index] = replace(table.columns[index], nullable=False)
        if key.name and any(k.name == key.name for k in table.keys):
            raise _Refused("duplicate-key", key.name)
        if key.kind == "primary" and any(k.kind == "primary" for k in table.keys):
            raise _Refused("duplicate-key", "primary key")
        label = {"primary": "pkey", "unique": "key", "index": "idx", "check": "check"}.get(key.kind, "")
        if not key.name and label and (key.kind == "check" or not key.has_expression):
            used = () if key.kind == "primary" or key.kind == "check" and len(key.columns) != 1 else key.columns
            key = replace(key, name=postgres_name(table.name, used, label, self._taken(self.tables.values(), table.schema)))
        table.keys.append(key)

    @staticmethod
    def _add_mysql_key(table: Table, key: Key) -> None:
        for name in key.columns:
            index = Catalog._index(table, name)
            if key.kind == "primary" and index is not None:
                table.columns[index] = replace(table.columns[index], nullable=False)
        # The server drops its own supporting index once a declared one covers it.
        table.keys = [k for k in table.keys if not (k.implicit and _covers(key, k.columns))]
        if not key.name and key.columns and not key.has_expression:
            key = replace(key, name=_free_name(key.columns[0], [k.name for k in table.keys]))
        elif key.name and any(_same(k.name, key.name) for k in table.keys):
            raise _Refused("duplicate-key", key.name)
        table.keys.append(key)

    @staticmethod
    def _add_foreign_key(table: Table, foreign: ForeignKey) -> None:
        for name in foreign.columns:
            Catalog._index(table, name)
        if not any(_covers(k, foreign.columns) for k in table.keys):
            name = foreign.name or foreign.index_name
            Catalog._add_mysql_key(table, Key("index", name, foreign.columns, foreign.place, implicit=True))
        if foreign.name and any(_same(f.name, foreign.name) for f in table.foreign_keys):
            raise _Refused("duplicate-key", foreign.name)
        if not foreign.name:
            prefix = f"{table.name}_ibfk_"
            used = [f.name.removeprefix(prefix) for f in table.foreign_keys if f.name.startswith(prefix)]
            number = max((int(u) for u in used if u.isdecimal()), default=0) + 1
            foreign = replace(foreign, name=f"{prefix}{number}")
        table.foreign_keys.append(replace(foreign, ref_schema=foreign.ref_schema or table.schema))

    @staticmethod
    def _index(table: Table, name: str) -> int | None:
        for index, column in enumerate(table.columns):
            if _same(column.name, name):
                return index
        if table.incomplete:
            return None  # the column may be in the part that could not be read
        raise _Refused("unknown-column", name)

    @staticmethod
    def _place(table: Table, column: Column, after: str | None, default: int) -> None:
        index = default
        if after == "":
            index = 0
        elif after is not None:
            found = Catalog._index(table, after)
            index = default if found is None else found + 1
        table.columns.insert(index, column)

    @staticmethod
    def _drop(table: Table, where: str, name: str, new: str | None = None) -> None:
        items = getattr(table, where)
        for index, item in enumerate(items):
            if _same(item.name, name):
                items[index : index + 1] = [] if new is None else [replace(item, name=new)]
                return
        if not table.incomplete:
            raise _Refused("unknown-key", name)

    def _pointing_at(self, table: Table) -> Iterable[tuple[Table, int, ForeignKey]]:
        for other in self.tables.values():
            if other.group == table.group:
                for index, foreign in enumerate(other.foreign_keys):
                    if (foreign.ref_schema, foreign.ref_table) == (table.schema, table.name):
                        yield other, index, foreign

    def _renamed_column(self, table: Table, old: str, new: str) -> None:
        if old == new:
            return
        table.keys = [replace(k, columns=_swap(k.columns, old, new)) for k in table.keys]
        table.foreign_keys = [replace(f, columns=_swap(f.columns, old, new)) for f in table.foreign_keys]
        for other, index, foreign in list(self._pointing_at(table)):
            other.foreign_keys[index] = replace(foreign, ref_columns=_swap(foreign.ref_columns, old, new))

    def _rename(self, table: Table, new: TableKey) -> None:
        if new == table.key:
            return
        if new in self.tables:
            raise _Refused("duplicate-table", new[2])
        for other, index, foreign in list(self._pointing_at(table)):
            other.foreign_keys[index] = replace(foreign, ref_schema=new[1], ref_table=new[2])
        old_prefix = f"{table.name}_ibfk_"
        table.foreign_keys = [
            replace(f, name=f"{new[2]}_ibfk_{f.name.removeprefix(old_prefix)}")
            if f.name.startswith(old_prefix)
            else f
            for f in table.foreign_keys
        ]
        del self.tables[table.key]
        table.schema, table.name = new[1], new[2]
        self.tables[new] = table

    # results

    def references(self) -> tuple[list[Reference], list[Gap]]:
        """Foreign keys as column pairs; a key whose either end is not in the catalog is a gap."""
        found: list[Reference] = []
        gaps: list[Gap] = []
        for table in self.tables.values():
            for foreign in table.foreign_keys:
                target = self.tables.get((table.group, foreign.ref_schema, foreign.ref_table))
                pairs = []
                if target is not None and len(foreign.columns) == len(foreign.ref_columns):
                    pairs = [
                        (table.column(a), target.column(b))
                        for a, b in zip(foreign.columns, foreign.ref_columns)
                    ]
                if target is None or not pairs or any(a is None or b is None for a, b in pairs):
                    wanted = f"{table.name} -> {foreign.ref_schema}.{foreign.ref_table}"
                    gaps.append(Gap("reference-unresolved", foreign.place, "FOREIGN KEY", wanted))
                    continue
                found += [
                    Reference(table.column_id(a.name), target.column_id(b.name), foreign.name, foreign.place)
                    for a, b in pairs
                    if a is not None and b is not None
                ]
        return found, gaps

    def all_schemas(self) -> dict[tuple[str, str], Place]:
        """Declared schemas plus those only known from a table in them."""
        found = dict(self.schemas)
        for table in self.tables.values():
            found.setdefault((table.group, table.schema), table.place)
        return found


def database_id(group: str) -> str:
    return new_id("database", group, "")


def table_id(key: TableKey) -> str:
    return new_id("table", key[0], f"{key[1]}/{key[2]}")


def schema_id(group: str, schema: str) -> str:
    return new_id("schema", group, schema)


# --- file order ---------------------------------------------------------------------------

_VERSIONED = re.compile(r"V(\d+(?:[._]\d+)*)__", re.IGNORECASE)
_REPEATABLE = re.compile(r"R__", re.IGNORECASE)
_UNDO = re.compile(
    r"(^|/)U\d+(?:[._]\d+)*__[^/]*$|\.(down|undo|rollback)\.sql$|(^|/)(revert|rollback|undo|down)/[^/]*$",
    re.IGNORECASE,
)


def is_undo_file(path: str) -> bool:
    """A file that takes a migration back; replaying it would erase the result."""
    return _UNDO.search(path.replace("\\", "/")) is not None


def _natural(text: str) -> tuple[tuple[int, int, str], ...]:
    parts = re.findall(r"\d+|\D+", text, re.ASCII)
    return tuple((0, int(p), "") if p[0] in "0123456789" else (1, 0, p) for p in parts)


def _file_key(path: str) -> tuple[object, ...]:
    *folders, name = path.split("/")
    versioned = _VERSIONED.match(name)
    folder_key = tuple(_natural(f) for f in folders)
    if versioned:
        numbers = [int(n) for n in re.split(r"[._]", versioned.group(1))]
        while numbers and numbers[-1] == 0:
            numbers.pop()
        return (0, tuple(numbers), folder_key, _natural(name), path)
    group = 2 if _REPEATABLE.match(name) else 1
    return (group, folder_key, (), _natural(name), path)


def order_files(paths: Iterable[str]) -> tuple[list[str], list[str]]:
    """Files in name order with numbers compared as numbers.

    Also returns the files whose position differs from plain text order although their name is
    not a `V<version>__` one: which order the project's own tool uses is not known here.
    """
    names = list(paths)
    ordered = sorted(names, key=_file_key)
    plain = [p for p in sorted(names) if not _VERSIONED.match(p.rsplit("/", 1)[-1])]
    ours = [p for p in ordered if not _VERSIONED.match(p.rsplit("/", 1)[-1])]
    return ordered, [a for a, b in zip(ours, plain) if a != b]
