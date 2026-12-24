"""PostgreSQL definition files -> changes. Standard library only.

What runs only when a function is called or a block is executed is not read: a block that may
change tables, and a call of a function of the source that does, are gaps.
"""

from __future__ import annotations

from bisect import bisect_right

from kagkit.adapters.ddl.mysql_lexer import RawStatement, Token, closing, inside, line_starts, phrases, split_items, spoken
from kagkit.adapters.ddl.mysql_sqlglot import _RANK, DDL_PHRASES, Tokens, _name, _Unread, _words
from kagkit.adapters.ddl.postgres_lexer import pieces, split
from kagkit.domain.db_schema import (
    POSTGRES,
    Action,
    AddColumn,
    AddForeignKey,
    AddKey,
    Column,
    ColumnDefault,
    ColumnFacts,
    CopyColumns,
    DropColumn,
    DropConstraint,
    ForeignKey,
    Gap,
    Inherit,
    Key,
    Place,
    RenameColumn,
    RenameConstraint,
    RenameTo,
    SetOptions,
    Statement,
    TableName,
)
from kagkit.ports.ddl import FileDdl

_LONG_TYPES = (
    ("NATIONAL", "CHARACTER", "VARYING"), ("NATIONAL", "CHAR", "VARYING"), ("NATIONAL", "CHARACTER"), ("NATIONAL", "CHAR"),
    ("DOUBLE", "PRECISION"), ("CHARACTER", "VARYING"), ("CHAR", "VARYING"), ("BIT", "VARYING"),
)
_SERIAL = frozenset("SERIAL SERIAL2 SERIAL4 SERIAL8 BIGSERIAL SMALLSERIAL".split())
_INTERVAL = frozenset("YEAR MONTH DAY HOUR MINUTE SECOND TO".split())
_TABLE_ITEM = frozenset("CONSTRAINT PRIMARY UNIQUE FOREIGN CHECK EXCLUDE".split())
# Words that end the expression after DEFAULT.
_ATTRIBUTE = frozenset(
    "CONSTRAINT NOT NULL DEFAULT PRIMARY UNIQUE REFERENCES CHECK GENERATED COLLATE DEFERRABLE INITIALLY STORAGE COMPRESSION".split())
_KEPT_ACTIONS = frozenset("OWNER ENABLE DISABLE FORCE NO CLUSTER SET RESET VALIDATE REPLICA NOT".split())
_OBJECTS = frozenset(
    """VIEW MATERIALIZED TRIGGER EVENT PROCEDURE FUNCTION AGGREGATE OPERATOR USER ROLE GROUP SERVER TABLESPACE TYPE DOMAIN
    SEQUENCE EXTENSION RULE POLICY CAST COLLATION CONVERSION LANGUAGE TRANSFORM PUBLICATION SUBSCRIPTION STATISTICS ACCESS
    TEXT DATABASE DEFAULT LARGE ROUTINE OWNED SYSTEM INDEX""".split())
_DATA = frozenset("INSERT UPDATE DELETE MERGE COPY TRUNCATE".split())
_OTHER = frozenset(
    """SET SELECT WITH LOCK START BEGIN COMMIT ROLLBACK SAVEPOINT RELEASE RESET ANALYZE GRANT REVOKE SHOW CALL PREPARE EXECUTE
    DEALLOCATE EXPLAIN ABORT END VACUUM REINDEX CLUSTER SECURITY REFRESH REASSIGN DISCARD COMMENT VALUES NOTIFY LISTEN
    UNLISTEN CHECKPOINT DECLARE FETCH CLOSE LOAD""".split())
_TIMING = ("NOT DEFERRABLE", "DEFERRABLE", "INITIALLY DEFERRED", "INITIALLY IMMEDIATE")


def _skip(words: tuple[str, ...], index: int, *phrases: str) -> tuple[int, bool]:
    """The index after the first of these phrases that stands here, and whether one does."""
    for phrase in phrases:
        wanted = tuple(phrase.split())
        if words[index : index + len(wanted)] == wanted:
            return index + len(wanted), True
    return index, False


def _called(tokens: list[Token]) -> tuple[str, ...]:
    """The names that a bracket follows."""
    return tuple(dict.fromkeys(
        t.text.lower() for t, after in zip(tokens, tokens[1:]) if t.kind == "word" and not t.text[0].isdigit() and after.text == "("))


def _table(tokens: Tokens, index: int) -> tuple[TableName, int]:
    parts = [_name(tokens, index)]
    index += 1
    while _words(tokens[index : index + 1]) == (".",):
        parts.append(_name(tokens, index + 1))
        index += 2
    if len(parts) > 3:
        raise _Unread("unsupported-syntax")
    index += _words(tokens[index : index + 1]) == ("*",)
    return TableName(parts[-2] if len(parts) > 1 else "", parts[-1]), index


def _list(tokens: Tokens, index: int) -> tuple[list[Tokens], int]:
    """The items of the bracket at `index`, and the index after it."""
    end = closing(tokens, index) if _words(tokens[index : index + 1]) == ("(",) else None
    if end is None:
        raise _Unread("unsupported-syntax")
    return [i for i in split_items(tokens[index + 1 : end]) if i], end + 1


def _names(tokens: Tokens, index: int) -> tuple[tuple[str, ...], int]:
    items, after = _list(tokens, index)
    if not items or any(len(i) != 1 for i in items):
        raise _Unread("unsupported-syntax")
    return tuple(_name(i, 0) for i in items), after


def _type(tokens: Tokens, index: int) -> tuple[str, int]:
    """The type as written (lower case) and the index after it. Types can be declared, so any name is one."""
    words = _words(tokens)
    size = next((len(t) for t in _LONG_TYPES if words[index : index + len(t)] == t), 0)
    if size:
        text = " ".join(words[index : index + size]).lower()
        index += size
    else:
        if words[index : index + 1] and words[index] in _ATTRIBUTE:
            raise _Unread("unknown-type")
        text = _name(tokens, index)
        index += 1
        while words[index : index + 1] == (".",):
            text = f"{text}.{_name(tokens, index + 1)}"
            index += 2
    if text == "interval":
        while words[index : index + 1] and words[index] in _INTERVAL:
            text, index = f"{text} {words[index].lower()}", index + 1
    if words[index : index + 1] == ("(",):
        items, index = _list(tokens, index)
        if not all(len(i) == 1 and i[0].kind in ("word", "name") for i in items):
            raise _Unread("unsupported-syntax")
        text += "(" + ",".join(i[0].value for i in items) + ")"
    if text.split("(")[0] in ("timestamp", "time"):
        for phrase in ("WITH TIME ZONE", "WITHOUT TIME ZONE"):
            index, there = _skip(words, index, phrase)
            text += f" {phrase.lower()}" if there else ""
    while words[index : index + 1] in (("[",), ("ARRAY",)):
        if words[index] == "ARRAY":
            text, index = f"{text}[]", index + 1
            continue
        end = next((i for i in range(index, min(index + 3, len(words))) if words[i] == "]"), None)
        if end is None:
            raise _Unread("unsupported-syntax")
        text, index = f"{text}[]", end + 1
    return text, index


class PostgresDdlReader:
    name = "postgres-ddl/1"

    def read(self, source: str, file: str, text: str) -> FileDdl:
        starts = line_starts(text)
        statements: list[Statement] = []
        for raw in split(text):
            reader = _StatementReader(source, file, starts, raw)
            if reader.words[:1] == ("\\",) and reader.words[1:2] in (("CONNECT",), ("C",)) and any(
                    s.action in ("create", "like") for s in statements):
                # From here on the tables belong to another database, whose schemas have the same names.
                reader.kind = "CONNECT"
                reader.gap(raw.tokens, _Unread("other-database"))
                statements.append(reader.made("unread", table=None))
                break
            statements += reader.read()
        made = phrases(spoken(pieces(text)), "CREATE TABLE", "CREATE UNLOGGED TABLE", "CREATE FOREIGN TABLE")
        return FileDdl(tuple(statements), len(made))


class _StatementReader:
    def __init__(self, source: str, file: str, starts: list[int], raw: RawStatement) -> None:
        self.source, self.file, self.starts, self.raw = source, file, starts, raw
        self.tokens = raw.tokens
        self.words = _words(raw.tokens)
        self.place = self._place(raw.tokens)
        self.gaps: list[Gap] = []
        self.table: TableName | None = None
        self.kind = " ".join(w for w in self.words[:2] if w.isalpha())

    def _place(self, tokens: Tokens) -> Place:
        first, last = tokens[0], tokens[-1]
        return Place(self.file, bisect_right(self.starts, first.start), bisect_right(self.starts, last.end - 1), self.source)

    def made(self, action: str, **more: object) -> Statement:
        values: dict[str, object] = {"table": self.table, "gaps": tuple(self.gaps), "kind": self.kind, "dialect": POSTGRES}
        return Statement(action, self.place, **{**values, **more})  # type: ignore[arg-type]

    def gap(self, tokens: Tokens, unread: _Unread, name: str = "") -> None:
        detail = ": ".join(p for p in (self.table.name if self.table else "", unread.detail or name) if p)
        self.gaps.append(Gap(unread.reason, self._place(tokens or self.tokens), self.kind, detail))

    def read(self) -> list[Statement]:
        try:
            if self.raw.broken:
                raise _Unread("unterminated")
            return self._dispatch()
        except _Unread as unread:
            self.gap(self.tokens, unread)
            return [self.made("create" if self.kind == "CREATE TABLE" and self.table else "unread")]

    def _dispatch(self) -> list[Statement]:
        w = self.words
        if w[0] == "\\":
            self.kind = ""
            if w[1:2] in (("I",), ("IR",), ("INCLUDE",), ("INCLUDE_RELATIVE",)):
                raise _Unread("includes-file")
            return []
        if w[0] == "SET" or w[:2] == ("RESET", "SEARCH_PATH") or w[0] == "SELECT" and "SET_CONFIG" in w[:5]:
            return self._search_path()
        if w[:2] == ("CREATE", "SCHEMA"):
            index, exists = _skip(w, 2, "IF NOT EXISTS")
            index += w[index : index + 1] == ("AUTHORIZATION",)
            if {"CREATE", "GRANT"} & set(w[index:]):
                raise _Unread("unsupported-syntax")
            return [self.made("create-schema", name=_name(self.tokens, index), if_exists=exists)]
        if w[:2] == ("DROP", "SCHEMA"):
            index, exists = _skip(w, 2, "IF EXISTS")
            return [self.made("drop-schema", name=_name(i, 0), if_exists=exists) for i in split_items(self.tokens[index:])]
        if w[0] == "CREATE" and "TABLE" in w[1:4]:
            index = w.index("TABLE") + 1
            if {"TEMP", "TEMPORARY"} & set(w[1:index]):
                self.kind = "CREATE TEMPORARY"
                return [self.made("skipped")]
            if set(w[1 : index - 1]) <= {"UNLOGGED", "FOREIGN"}:
                self.kind = "CREATE TABLE"
                return self._create(index)
        if w[:2] == ("DROP", "TABLE") or w[:3] == ("DROP", "FOREIGN", "TABLE"):
            index, exists = _skip(w, w.index("TABLE") + 1, "IF EXISTS")
            found = []
            for item in split_items(self.tokens[index:]):
                self.table, after = _table(item, 0)
                if set(_words(item[after:])) - {"CASCADE", "RESTRICT"}:
                    raise _Unread("unsupported-syntax")
                found.append(self.made("drop", if_exists=exists))
            return found
        if w[:2] == ("ALTER", "TABLE") or w[:3] == ("ALTER", "FOREIGN", "TABLE"):
            return self._alter(w.index("TABLE") + 1)
        if w[0] == "CREATE" and "INDEX" in w[1:3]:
            return self._create_index()
        if w[:2] == ("DROP", "INDEX"):
            index, _ = _skip(w, 2, "CONCURRENTLY")
            index, exists = _skip(w, index, "IF EXISTS")
            return [self.made("drop-index", target=_table(i, 0)[0], if_exists=exists) for i in split_items(self.tokens[index:])]
        if w[:2] == ("ALTER", "INDEX"):
            index, exists = _skip(w, 2, "IF EXISTS")
            target, index = _table(self.tokens, index)
            if w[index : index + 2] == ("RENAME", "TO"):
                return [self.made("rename-index", target=target, name=_name(self.tokens, index + 2), if_exists=exists)]
            return [self.made("skipped")]
        if w[:2] == ("COMMENT", "ON"):
            return self._comment()
        return self._not_structure()

    def _search_path(self) -> list[Statement]:
        w = self.words
        strings = [t.value for t in self.tokens if t.kind == "string"]
        if "SEARCH_PATH" in w:
            rest = self.tokens[w.index("SEARCH_PATH") + 1 :]
            rest = rest[1:] if _words(rest[:1]) in (("TO",), ("=",)) else rest
            items = [] if _words(rest) == ("DEFAULT",) else [i[0].value for i in split_items(rest) if len(i) == 1]
        elif w[0] == "SELECT" and strings[:1] == ["search_path"] and len(strings) == 2:
            items = [p.strip().strip('"') for p in strings[1].split(",")]
        elif w[:2] == ("SET", "SCHEMA") and len(w) == 3:
            items = [self.tokens[2].value]
        else:
            self.kind = w[0]
            return [self.made("skipped")]
        self.kind = "SET SEARCH_PATH"
        return [self.made("use", path=tuple(i for i in items if i not in ("$user", "pg_catalog", "pg_temp")))]

    def _not_structure(self) -> list[Statement]:
        w = self.words
        if w[0] in _DATA:
            self.kind = w[0]
            return [self.made("skipped")]
        if w[0] == "DO":
            self.kind = "DO"
        elif w[0] in ("CREATE", "ALTER", "DROP", "IMPORT"):
            found = next((x for x in w[1:9] if x in _OBJECTS), "")
            if not found:
                raise _Unread("unsupported-statement")
            self.kind = f"{w[0]} {found}"
        elif w[0] in _OTHER:
            self.kind = w[0]
            if w[0] == "SELECT" and "INTO" in w:
                raise _Unread("columns-from-query")
        else:
            self.kind = ""  # may be any text, so it is not repeated
            raise _Unread("unsupported-statement")
        if self.kind in ("CREATE VIEW", "CREATE MATERIALIZED"):
            index, _ = _skip(w, w.index("VIEW") + 1, "IF NOT EXISTS")
            self.table, _ = _table(self.tokens, index)
            return [self.made("view")]
        said = list(inside((t for t in self.tokens if t.kind in ("body", "string")), pieces))
        words = frozenset(t.text if t.kind == "word" else t.value for t in said if t.kind in ("word", "name"))
        changes = bool(phrases([t.upper for t in said], *DDL_PHRASES))
        if self.kind in ("CREATE FUNCTION", "CREATE PROCEDURE"):
            # Runs when it is called: it changes tables itself, or through another function.
            inner = () if changes else _called(said)
            if inner or changes:
                at = min(w.index(x) for x in ("FUNCTION", "PROCEDURE") if x in w)
                return [self.made("defines", name=_table(self.tokens, at + 1)[0].name, calls=inner)]
        elif self.kind == "DO" and changes:
            self.gap(self.tokens, _Unread("dynamic-ddl"))
            return [self.made("unread", mentions=words)]
        elif w[0] in ("SELECT", "CALL", "DO"):
            code = said if w[0] == "DO" else [t for t in self.tokens if t.kind != "string"]
            return [self.made("calls", calls=_called(code), mentions=words)]
        return [self.made("skipped")]

    def _comment(self) -> list[Statement]:
        w, tokens = self.words, self.tokens
        text = tokens[-1].value if tokens[-1].kind == "string" else ""
        if w[2:3] == ("TABLE",):
            self.table, _ = _table(tokens, 3)
            return [self.made("alter", changes=(SetOptions({"comment": text}),))]
        if w[2:3] == ("COLUMN",):
            names = [t.value for t in tokens[3 : w.index("IS") if "IS" in w else len(w)] if t.kind != "punct"]
            if len(names) not in (2, 3, 4):
                raise _Unread("unsupported-syntax")
            self.table = TableName(names[-3] if len(names) > 2 else "", names[-2])
            return [self.made("alter", changes=(ColumnFacts(names[-1], {"comment": text}),))]
        return [self.made("skipped")]

    # CREATE

    def _create(self, index: int) -> list[Statement]:
        index, exists = _skip(self.words, index, "IF NOT EXISTS")
        self.table, index = _table(self.tokens, index)
        w = self.words
        changes: list[Action] = []
        items: list[Tokens] = []
        partition = w[index : index + 2] == ("PARTITION", "OF")
        if partition:
            parent, index = _table(self.tokens, index + 2)
            changes.append(Inherit(parent, True))
        elif w[index : index + 1] == ("OF",):
            raise _Unread("unsupported-syntax")
        listed = w[index : index + 1] == ("(",)
        if listed:
            items, index = _list(self.tokens, index)
        tail = w[index:]
        if "INHERITS" in tail:
            parents, _ = _list(self.tokens, index + tail.index("INHERITS") + 1)
            changes += [Inherit(_table(p, 0)[0], False) for p in parents]
        if "AS" in tail:
            self.gap(self.tokens, _Unread("columns-from-query"))
            items = []
        elif not listed and not partition:
            raise _Unread("unsupported-syntax")
        for item in items:
            changes += self._definition(item, partition)
        columns = {c.column.name for c in changes if isinstance(c, AddColumn)}
        changes = [self._check_named(c, columns) for c in changes]
        changes.sort(key=lambda c: -1 if isinstance(c, (Inherit, CopyColumns)) else _RANK.get(type(c), 2))
        return [self.made("create", changes=tuple(changes), if_exists=exists)]

    @staticmethod
    def _check_named(change: Action, columns: set[str]) -> Action:
        """A check lists the words of its expression; only the columns among them stay."""
        match change:
            case AddKey(Key(kind="check") as check):
                used = tuple(c for c in dict.fromkeys(check.columns) if c in columns)
                return AddKey(Key("check", check.name, used, check.place, True))
        return change

    def _definition(self, item: Tokens, of_partition: bool) -> list[Action]:
        """One column or constraint; what cannot be read is recorded as a gap and left out."""
        try:
            if item[0].upper in _TABLE_ITEM:
                return self._constraint(item)
            if item[0].upper == "LIKE":
                table, after = _table(item, 1)
                w = _words(item[after:])
                return [CopyColumns(table, frozenset(b for a, b in zip(w, w[1:]) if a == "INCLUDING"))]
            if of_partition:
                return self._attributes(item[1:], _name(item, 0), item)[1]
            column, extra = self._column(item)
            return [AddColumn(column), *extra]
        except _Unread as unread:
            self.gap(item, unread, item[0].value if item[0].kind == "name" else "")
            return []

    def _column(self, item: Tokens) -> tuple[Column, list[Action]]:
        name = _name(item, 0)
        try:
            type_text, index = _type(item, 1)
            facts, extra = self._attributes(item[index:], name, item)
        except _Unread as unread:
            raise _Unread(unread.reason, name) from None
        if type_text.upper() in _SERIAL:
            facts = {"nullable": False, "auto_increment": True, "has_default": True, **facts}
        return Column(name, type_text, self._place(item), **facts), extra  # type: ignore[arg-type]

    def _attributes(self, tokens: Tokens, column: str, item: Tokens) -> tuple[dict[str, object], list[Action]]:
        w, index, place = _words(tokens), 0, self._place(item)
        facts: dict[str, object] = {}
        extra: list[Action] = []
        named = ""
        while index < len(tokens):
            word, after = w[index], w[index + 1 : index + 2]
            if word == "CONSTRAINT":
                named, index = _name(tokens, index + 1), index + 2
                continue
            if word == "NOT" and after == ("NULL",):
                facts["nullable"], index = False, index + 2
            elif word == "NULL":
                index += 1
            elif word == "DEFAULT":
                facts["has_default"] = after != ("NULL",)
                index, depth = index + 2, 1 if after == ("(",) else 0
                while index < len(tokens) and (depth or w[index] not in _ATTRIBUTE):
                    depth += (w[index] in ("(", "[")) - (w[index] in (")", "]"))
                    index += 1
            elif word == "PRIMARY" and after == ("KEY",):
                extra.append(AddKey(Key("primary", named, (column,), place)))
                facts["nullable"], index = False, self._index_options(tokens, index + 2)
            elif word == "UNIQUE":
                extra.append(AddKey(Key("unique", named, (column,), place)))
                index = self._index_options(tokens, index + 1)
            elif word == "CHECK":
                extra.append(AddKey(Key("check", named, (column,), place, True)))
                index, _ = _skip(w, _list(tokens, index + 1)[1], "NO INHERIT")
            elif word == "REFERENCES":
                foreign, index = self._reference(tokens, index, (column,), named, place)
                extra.append(AddForeignKey(foreign))
            elif word == "GENERATED":
                index, _ = _skip(w, index + 1, "ALWAYS", "BY DEFAULT")
                if w[index : index + 2] == ("AS", "IDENTITY"):
                    facts |= {"auto_increment": True, "nullable": False}
                    index += 2
                    index = _list(tokens, index)[1] if w[index : index + 1] == ("(",) else index
                elif w[index : index + 2] == ("AS", "("):
                    facts["generated"] = True
                    index, _ = _skip(w, _list(tokens, index + 1)[1], "STORED", "VIRTUAL")
                else:
                    raise _Unread("unsupported-syntax")
            elif word == "COLLATE":
                table, index = _table(tokens, index + 1)
                facts["collation"] = table.name
            elif word in ("STORAGE", "COMPRESSION") and after:
                index += 2
            elif word == "OPTIONS" and after == ("(",):
                index = _list(tokens, index + 1)[1]
            else:
                index, there = _skip(w, index, *_TIMING, "WITH OPTIONS")
                if not there:
                    raise _Unread("unsupported-syntax")
            named = ""
        return facts, extra

    @staticmethod
    def _index_options(tokens: Tokens, index: int) -> int:
        """NULLS NOT DISTINCT, INCLUDE (..), WITH (..), USING INDEX TABLESPACE x."""
        w = _words(tokens)
        while True:
            index, one = _skip(w, index, "NULLS NOT DISTINCT", "NULLS DISTINCT")
            if w[index : index + 2] in (("INCLUDE", "("), ("WITH", "(")):
                index, one = _list(tokens, index + 1)[1], True
            elif w[index : index + 3] == ("USING", "INDEX", "TABLESPACE"):
                index, one = index + 4, True
            if not one:
                return index

    @staticmethod
    def _reference(tokens: Tokens, index: int, columns: tuple[str, ...], name: str, place: Place) -> tuple[ForeignKey, int]:
        """`REFERENCES t (c) ON DELETE ..`; without columns it means the primary key of `t`."""
        target, index = _table(tokens, index + 1)
        w = _words(tokens)
        wanted: tuple[str, ...] = ()
        if w[index : index + 1] == ("(",):
            wanted, index = _names(tokens, index)
        while True:
            index, one = _skip(w, index, "MATCH FULL", "MATCH PARTIAL", "MATCH SIMPLE")
            if w[index : index + 2] in (("ON", "DELETE"), ("ON", "UPDATE")):
                index, one = _skip(w, index + 2, "NO ACTION", "RESTRICT", "CASCADE", "SET NULL", "SET DEFAULT")
                if not one:
                    raise _Unread("unsupported-syntax")
                if w[index - 2] == "SET" and w[index : index + 1] == ("(",):
                    index = _list(tokens, index)[1]
            if not one:
                return ForeignKey(name, columns, target.schema, target.name, wanted, place), index

    def _constraint(self, item: Tokens) -> list[Action]:
        w, index, name = _words(item), 0, ""
        place = self._place(item)
        if w[0] == "CONSTRAINT":
            name, index = _name(item, 1), 2
        kind = (w[index : index + 1] or ("",))[0]
        if w[index : index + 2] == ("PRIMARY", "KEY") or kind == "UNIQUE":
            start, _ = _skip(w, index + 1 + (kind == "PRIMARY"), "NULLS NOT DISTINCT", "NULLS DISTINCT")
            columns, end = _names(item, start)
            self._end(item, self._index_options(item, end))
            return [AddKey(Key(kind.lower(), name, columns, place))]
        if w[index : index + 2] == ("FOREIGN", "KEY"):
            columns, end = _names(item, index + 2)
            if w[end : end + 1] != ("REFERENCES",):
                raise _Unread("unsupported-syntax", name)
            foreign, end = self._reference(item, end, columns, name, place)
            self._end(item, end)
            return [AddForeignKey(foreign)]
        if kind == "CHECK":
            inside = item[index + 1 : _list(item, index + 1)[1]]
            used = tuple(t.value for t in inside if t.kind in ("word", "name"))
            return [AddKey(Key("check", name, used, place, True))]
        if kind == "EXCLUDE":
            return [AddKey(Key("exclude", name, (), place, True))]
        raise _Unread("unsupported-syntax", name)

    @staticmethod
    def _end(item: Tokens, index: int) -> None:
        w = _words(item)
        while index < len(w):
            index, there = _skip(w, index, *_TIMING, "NOT VALID")
            if not there:
                raise _Unread("unsupported-syntax")

    def _create_index(self) -> list[Statement]:
        w = self.words
        self.kind = "CREATE INDEX"
        index, _ = _skip(w, w.index("INDEX") + 1, "CONCURRENTLY")
        index, exists = _skip(w, index, "IF NOT EXISTS")
        name = ""
        if w[index : index + 1] != ("ON",):
            name, index = _name(self.tokens, index), index + 1
        index, there = _skip(w, index, "ON ONLY", "ON")
        if not there:
            raise _Unread("unsupported-syntax")
        self.table, index = _table(self.tokens, index)
        if w[index : index + 1] == ("USING",):
            index += 2
        items, index = _list(self.tokens, index)
        plain = [i for i in items if i[0].kind in ("word", "name") and _words(i[1:2]) not in (("(",), (".",))]
        # A unique index over a part of the rows does not make the column unique.
        kind = "unique" if w[1] == "UNIQUE" and "WHERE" not in w[index:] else "index"
        made = Key(kind, name, tuple(i[0].value for i in plain), self.place, len(plain) != len(items))
        return [self.made("alter", changes=(AddKey(made, exists),))]

    # ALTER

    def _alter(self, index: int) -> list[Statement]:
        w = self.words
        self.kind = "ALTER TABLE"
        if w[index : index + 3] == ("ALL", "IN", "TABLESPACE"):
            return [self.made("skipped")]
        index, exists = _skip(w, index, "IF EXISTS")
        index, only = _skip(w, index, "ONLY")
        self.table, index = _table(self.tokens, index)
        changes: list[Action] = []
        for item in split_items(self.tokens[index:]):
            try:
                changes += self._action(item) if item else []
            except _Unread as unread:
                self.gap(item, unread)
        changes.sort(key=lambda c: _RANK.get(type(c), 2))
        return [self.made("alter", changes=tuple(changes), if_exists=exists, only=only)]

    def _action(self, item: Tokens) -> list[Action]:
        w = _words(item)
        verb = w[0]
        if verb == "ADD":
            if w[1:2] and w[1] in _TABLE_ITEM:
                if "INDEX" in w and "(" not in w:
                    raise _Unread("unsupported-syntax", "USING INDEX")
                return self._constraint(item[1:])
            index, _ = _skip(w, 1, "COLUMN")
            index, exists = _skip(w, index, "IF NOT EXISTS")
            column, extra = self._column(item[index:])
            # With IF NOT EXISTS the keys belong to the column: no new column, no keys.
            return [AddColumn(column, None, True, tuple(extra))] if exists else [AddColumn(column), *extra]
        if verb in ("DROP", "RENAME"):
            if w[1:2] == ("TO",):
                return [RenameTo(TableName("", _name(item, 2)))]
            index, constraint = _skip(w, 1, "CONSTRAINT")
            index = index if constraint else _skip(w, index, "COLUMN")[0]
            if verb == "RENAME":
                if w[index + 1 : index + 2] != ("TO",):
                    raise _Unread("unsupported-syntax")
                return [(RenameConstraint if constraint else RenameColumn)(_name(item, index), _name(item, index + 2))]
            index, exists = _skip(w, index, "IF EXISTS")
            name = _name(item, index)
            if set(w[index + 1 :]) - {"CASCADE", "RESTRICT"}:
                raise _Unread("unsupported-syntax")
            return [DropConstraint(name, exists) if constraint else DropColumn(name, exists)]
        if w[:2] == ("SET", "SCHEMA"):
            return [RenameTo(TableName(_name(item, 2), ""))]
        if verb == "ALTER" and w[1:2] != ("CONSTRAINT",):
            return self._alter_column(item, _skip(w, 1, "COLUMN")[0])
        if verb == "INHERIT":
            return [Inherit(_table(item, 1)[0], False)]
        if w[:2] == ("NO", "INHERIT"):
            return [Inherit(_table(item, 2)[0], False, ends=True)]
        if w[:2] in (("ATTACH", "PARTITION"), ("DETACH", "PARTITION")):
            return [Inherit(_table(item, 2)[0], True, ends=verb == "DETACH", child=True)]
        if verb in _KEPT_ACTIONS or verb == "ALTER":
            return []
        raise _Unread("unsupported-action")

    @staticmethod
    def _alter_column(item: Tokens, index: int) -> list[Action]:
        name, w = _name(item, index), _words(item)
        rest = w[index + 1 :]
        if rest[:1] == ("TYPE",) or rest[:3] == ("SET", "DATA", "TYPE"):
            type_text, after = _type(item, index + (2 if rest[0] == "TYPE" else 4))
            facts: dict[str, object] = {"type": type_text}
            if w[after : after + 1] == ("COLLATE",):
                table, after = _table(item, after + 1)
                facts["collation"] = table.name
            if w[after:] and w[after] != "USING":
                raise _Unread("unsupported-syntax", name)
            return [ColumnFacts(name, facts)]
        if rest[:2] == ("SET", "DEFAULT"):
            return [ColumnDefault(name, rest[2:] != ("NULL",))]
        if rest == ("DROP", "DEFAULT"):
            return [ColumnDefault(name, False)]
        if rest in (("SET", "NOT", "NULL"), ("DROP", "NOT", "NULL")):
            return [ColumnFacts(name, {"nullable": rest[0] == "DROP"})]
        if rest[:2] == ("ADD", "GENERATED"):
            return [ColumnFacts(name, {"auto_increment": True})]
        if rest[:2] == ("DROP", "IDENTITY"):
            return [ColumnFacts(name, {"auto_increment": False})]
        if rest[:2] == ("DROP", "EXPRESSION"):
            return [ColumnFacts(name, {"generated": False})]
        if rest[:1] in (("SET",), ("RESET",), ("RESTART",)):
            return []
        raise _Unread("unsupported-syntax", name)
