"""Database structure read from definition files: database -> schema -> table -> column.

A reader turns each statement into one change; `Catalog.apply` replays the changes in order.
A change that cannot be applied, and every statement that could not be read, becomes a gap.
A table touched by such a statement is marked `incomplete`. Nothing here holds data values:
defaults are only known to exist, and an enum keeps the number of its values.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace

from kagkit.domain.node_id import new_id

TableKey = tuple[str, str, str]  # (database group, schema, table)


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


@dataclass(frozen=True)
class AddColumn:
    column: Column
    after: str | None = None  # "" = first, None = last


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


@dataclass(frozen=True)
class ColumnDefault:
    name: str
    has_default: bool


@dataclass(frozen=True)
class AddKey:
    key: Key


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
)


@dataclass(frozen=True)
class Statement:
    """One change. `action`: create | like | alter | drop | rename | use | create-schema |
    drop-schema | skipped | unread."""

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

    # replay

    def apply(self, ddl: SourceDdl) -> None:
        for _, statements in ddl.statements:
            current = ddl.schema  # a USE lasts until the end of its own file
            for statement in statements:
                self.gaps.extend(statement.gaps)
                if statement.action == "use":
                    current = statement.name
                    continue
                if statement.action == "skipped":
                    self.skipped[statement.kind] = self.skipped.get(statement.kind, 0) + 1
                    continue
                try:
                    self._apply(ddl.group, current, statement)
                except _Refused as refused:
                    self._gap(refused.reason, statement, refused.detail)

    def _gap(self, reason: str, statement: Statement, detail: str) -> None:
        self.gaps.append(Gap(reason, statement.place, statement.kind, detail))

    def _key(self, group: str, current: str, name: TableName) -> TableKey:
        schema = name.schema or current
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
                del self.tables[key]
            return
        if s.table is None:  # its gap is already recorded
            for table in self.tables.values():
                if table.group == group and table.name in s.mentions:
                    table.incomplete = True
            return
        key = self._key(group, current, s.table)
        table = self.tables.get(key)
        if s.action in ("create", "like"):
            if table is not None:
                if not s.if_exists:
                    table.incomplete = True
                    raise _Refused("duplicate-table", s.table.name)
                return
            template = None
            if s.action == "like":
                assert s.target is not None
                template = self.tables.get(self._key(group, current, s.target))
            created = Table(*key, s.place, incomplete=bool(s.gaps))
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
            if s.action == "unread" or s.if_exists:
                return
            raise _Refused("unknown-table", s.table.name)
        if s.action == "unread":
            table.incomplete = True
            return
        if s.action == "drop":
            del self.tables[key]
            return
        if s.action == "rename":
            assert s.target is not None
            self._rename(table, self._key(group, current, s.target))
            table.changed_at.append(s.place)
            return
        table.changed_at.append(s.place)
        table.incomplete = table.incomplete or bool(s.gaps)
        self._change(table, s, current)

    def _change(self, table: Table, s: Statement, current: str) -> None:
        for action in s.changes:
            try:
                self._one(table, action, current)
            except _Refused as refused:
                table.incomplete = True
                self._gap(refused.reason, s, f"{table.name}: {refused.detail}")

    # one action

    def _one(self, table: Table, action: Action, current: str) -> None:
        match action:
            case AddColumn(column, after):
                if table.column(column.name) is not None:
                    raise _Refused("duplicate-column", column.name)
                self._place(table, column, after, len(table.columns))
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
            case DropColumn(name):
                index = self._index(table, name)
                if index is not None:
                    table.columns.pop(index)
                kept = []
                for key in table.keys:
                    left = tuple(c for c in key.columns if not _same(c, name))
                    if left or key.has_expression:
                        kept.append(replace(key, columns=left))
                table.keys = kept
            case ColumnDefault(name, has_default):
                index = self._index(table, name)
                if index is not None:
                    table.columns[index] = replace(table.columns[index], has_default=has_default)
            case AddKey(key):
                self._add_key(table, key)
            case DropKey(name):
                self._drop(table, "keys", name)
            case RenameKey(old, new):
                self._drop(table, "keys", old, new)
            case AddForeignKey(foreign):
                self._add_foreign_key(table, foreign)
            case DropForeignKey(name):
                self._drop(table, "foreign_keys", name)
            case DropConstraint(name):
                where = "foreign_keys" if any(_same(f.name, name) for f in table.foreign_keys) else "keys"
                self._drop(table, where, name)
            case SetOptions(options):
                self._set_options(table, options)
            case ConvertCharset(options):
                self._set_options(table, options)
                table.columns = [replace(c, charset="", collation="") for c in table.columns]
            case RenameTo(name):
                self._rename(table, self._key(table.group, current, name))

    @staticmethod
    def _set_options(table: Table, options: Mapping[str, str]) -> None:
        if "charset" in options:
            table.options.pop("collation", None)  # back to the default of the new set
        table.options.update(options)

    # MySQL names unnamed keys by a documented rule, and later statements use those names.

    @staticmethod
    def _add_key(table: Table, key: Key) -> None:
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
            Catalog._add_key(table, Key("index", name, foreign.columns, foreign.place, implicit=True))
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
_UNDO = re.compile(r"(^|/)U\d+(?:[._]\d+)*__[^/]*$|\.(down|undo|rollback)\.sql$", re.IGNORECASE)


def is_undo_file(path: str) -> bool:
    """A file that takes a migration back; replaying it would erase the result."""
    return _UNDO.search(path) is not None


def _natural(text: str) -> tuple[tuple[int, int, str], ...]:
    parts = re.findall(r"\d+|\D+", text, re.ASCII)
    return tuple((0, int(p), "") if p[0] in "0123456789" else (1, 0, p) for p in parts)


def _file_key(path: str) -> tuple[object, ...]:
    *folders, name = path.split("/")
    versioned = _VERSIONED.match(name)
    if versioned:
        numbers = [int(n) for n in re.split(r"[._]", versioned.group(1))]
        while numbers and numbers[-1] == 0:
            numbers.pop()
        rank: tuple[object, ...] = (0, tuple(numbers))
    else:
        rank = (2 if _REPEATABLE.match(name) else 1, ())
    return (tuple(_natural(f) for f in folders), rank, _natural(name), path)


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
