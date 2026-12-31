"""MySQL definition files -> changes.

The lexer in this package finds statements, items, names and column types; `sqlglot` reads one
column's attributes or one key at a time. It is not given more because, measured at the pinned
version, it turns REAL into FLOAT without a word, rejects FLOAT UNSIGNED and spatial types, and
fails the whole statement on PARTITION BY RANGE with two partitions.
"""

from __future__ import annotations

import logging
from bisect import bisect_right

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from gungye_wiki.adapters.ddl.mysql_lexer import (
    RawStatement,
    Token,
    inside,
    line_starts,
    phrases,
    pieces,
    spoken,
    closing,
    split,
    split_items,
)
from gungye_wiki.domain.db_schema import (
    Action,
    AddColumn,
    AddForeignKey,
    AddKey,
    ChangeColumn,
    Column,
    ColumnDefault,
    ConvertCharset,
    DropColumn,
    DropConstraint,
    DropForeignKey,
    DropKey,
    ForeignKey,
    Gap,
    Key,
    Place,
    RenameColumn,
    RenameKey,
    RenameTo,
    SetOptions,
    Statement,
    TableName,
)
from gungye_wiki.ports.ddl import FileDdl

PINNED = "30.41.0"

Tokens = tuple[Token, ...]

_NUMERIC = "TINYINT SMALLINT MEDIUMINT INT INTEGER BIGINT DECIMAL DEC NUMERIC FIXED FLOAT DOUBLE REAL".split()
_TYPES = frozenset(
    _NUMERIC
    + """BIT BOOL BOOLEAN SERIAL DATE TIME DATETIME TIMESTAMP YEAR CHAR CHARACTER VARCHAR NCHAR
    NVARCHAR BINARY VARBINARY TINYBLOB BLOB MEDIUMBLOB LONGBLOB TINYTEXT TEXT MEDIUMTEXT LONGTEXT
    LONG ENUM SET JSON VECTOR GEOMETRY POINT LINESTRING POLYGON MULTIPOINT MULTILINESTRING
    MULTIPOLYGON GEOMETRYCOLLECTION GEOMCOLLECTION""".split()
)
_LONG_TYPES = (
    ("NATIONAL", "CHARACTER", "VARYING"),
    ("NATIONAL", "CHAR", "VARYING"),
    ("NATIONAL", "CHARACTER"),
    ("NATIONAL", "CHAR"),
    ("NATIONAL", "VARCHAR"),
    ("DOUBLE", "PRECISION"),
    ("CHARACTER", "VARYING"),
    ("CHAR", "VARYING"),
    ("LONG", "VARCHAR"),
    ("LONG", "VARBINARY"),
)
_KEY_WORDS = frozenset("PRIMARY KEY INDEX UNIQUE FULLTEXT SPATIAL CONSTRAINT FOREIGN CHECK".split())
# Attributes that say nothing this map records and that the parser rejects.
_DROPPED_FLAGS = frozenset({"VISIBLE"})
_DROPPED_PAIRS = frozenset("SRID COLUMN_FORMAT STORAGE ENGINE_ATTRIBUTE SECONDARY_ENGINE_ATTRIBUTE".split())
_IGNORED_CONSTRAINTS = (
    exp.OnUpdateColumnConstraint,
    exp.InvisibleColumnConstraint,
    exp.BinaryColumnConstraint,
    exp.CheckColumnConstraint,
)
_IGNORED_ACTIONS = frozenset(
    """ALGORITHM LOCK FORCE ORDER ENABLE DISABLE DISCARD IMPORT WITH WITHOUT PARTITION REORGANIZE
    COALESCE TRUNCATE EXCHANGE ANALYZE CHECK OPTIMIZE REBUILD REPAIR REMOVE AUTO_INCREMENT
    AVG_ROW_LENGTH CHECKSUM COMPRESSION CONNECTION DATA DELAY_KEY_WRITE ENCRYPTION INSERT_METHOD
    KEY_BLOCK_SIZE MAX_ROWS MIN_ROWS PACK_KEYS ROW_FORMAT STATS_AUTO_RECALC STATS_PERSISTENT
    STATS_SAMPLE_PAGES TABLESPACE UNION AUTOEXTEND_SIZE""".split()
)
_OPTIONS = frozenset("ENGINE DEFAULT CHARSET CHARACTER COLLATE COMMENT".split())
_OBJECTS = "VIEW TRIGGER PROCEDURE FUNCTION EVENT USER ROLE SERVER TABLESPACE LOGFILE UNDO RESOURCE SPATIAL".split()
_DATA = frozenset("INSERT REPLACE UPDATE DELETE LOAD".split())
_OTHER = frozenset(
    """SET SELECT WITH LOCK UNLOCK START BEGIN COMMIT ROLLBACK SAVEPOINT RELEASE FLUSH RESET ANALYZE
    OPTIMIZE CHECK REPAIR GRANT REVOKE TRUNCATE SHOW CALL PREPARE EXECUTE DEALLOCATE DO DESCRIBE DESC
    EXPLAIN""".split()
)
DDL_PHRASES = ("CREATE TABLE", "ALTER TABLE", "DROP TABLE", "RENAME TABLE", "CREATE INDEX", "CREATE UNIQUE INDEX", "DROP INDEX", "DROP UNIQUE INDEX")
# MySQL applies the parts of one ALTER TABLE together; this order gives the same result.
_RANK: dict[type, int] = {
    DropForeignKey: 0,
    DropConstraint: 0,
    DropKey: 0,
    DropColumn: 1,
    AddKey: 3,
    AddForeignKey: 4,
    RenameTo: 5,
}


class _Unread(Exception):
    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(reason)
        self.reason, self.detail = reason, detail


def _words(tokens: Tokens) -> tuple[str, ...]:
    return tuple(t.upper for t in tokens)


def _render(tokens: Tokens) -> str:
    parts: list[str] = []
    for index, token in enumerate(tokens):
        if index and token.start != tokens[index - 1].end:
            parts.append(" ")
        parts.append(token.text)
    return "".join(parts)


def _name(tokens: Tokens, index: int) -> str:
    if index < len(tokens) and tokens[index].kind in ("word", "name") and tokens[index].value:
        return tokens[index].value
    raise _Unread("unsupported-syntax")


def _table_name(tokens: Tokens, index: int) -> tuple[TableName, int]:
    first = _name(tokens, index)
    if _words(tokens[index + 1 : index + 2]) == (".",):
        return TableName(first, _name(tokens, index + 2)), index + 3
    return TableName("", first), index + 1


def _only(tokens: Tokens, index: int) -> str:
    """The name at `index`, which must be the last thing written."""
    name = _name(tokens, index)
    if any(w not in ("RESTRICT", "CASCADE") for w in _words(tokens[index + 1 :])):
        raise _Unread("unsupported-syntax", name)
    return name


def _parse_item(sql: str) -> exp.Expression:
    try:
        parsed = sqlglot.parse(f"CREATE TABLE t ({sql})", read="mysql")
    except (SqlglotError, RecursionError):
        raise _Unread("unsupported-syntax") from None  # the parser's message quotes the source
    created = parsed[0] if len(parsed) == 1 else None
    if isinstance(created, exp.Create) and isinstance(created.this, exp.Schema):
        if len(created.this.expressions) == 1:
            return created.this.expressions[0]
    raise _Unread("unsupported-syntax")


def _type(tokens: Tokens) -> tuple[str, int]:
    """The column type as written (lower case) and the index after it."""
    words = _words(tokens)
    size = next((len(t) for t in _LONG_TYPES if words[: len(t)] == t), 0)
    if not size:
        if not words or words[0] not in _TYPES:
            raise _Unread("unknown-type")
        size = 1
    text = " ".join(words[:size]).lower()
    if words[size : size + 1] == ("(",):
        end = closing(tokens, size)
        if end is None:
            raise _Unread("unsupported-syntax")
        arguments = split_items(tokens[size + 1 : end])
        if words[0] in ("ENUM", "SET"):
            text += f"({len(arguments)} values)"
        elif all(len(a) == 1 and a[0].text.isdecimal() for a in arguments):
            text += "(" + ",".join(a[0].text for a in arguments) + ")"
        else:
            raise _Unread("unsupported-syntax")
        size = end + 1
    while words[0] in _NUMERIC and words[size : size + 1] and words[size] in ("UNSIGNED", "SIGNED", "ZEROFILL"):
        text += "" if words[size] == "SIGNED" else " " + words[size].lower()
        size += 1
    return text, size


def _position(tokens: Tokens) -> tuple[Tokens, str | None]:
    """Split a trailing FIRST or AFTER <column> off a column definition."""
    words = _words(tokens)
    if words[-1:] == ("FIRST",):
        return tokens[:-1], ""
    if words[-2:-1] == ("AFTER",):
        return tokens[:-2], _name(tokens, len(tokens) - 1)
    return tokens, None


def _without_dropped(tokens: Tokens) -> Tokens:
    kept: list[Token] = []
    depth = index = 0
    while index < len(tokens):
        word = tokens[index].upper
        depth += (word == "(") - (word == ")")
        if depth == 0 and word in _DROPPED_FLAGS:
            index += 1
        elif depth == 0 and word in _DROPPED_PAIRS:
            index += 3 if _words(tokens[index + 1 : index + 2]) == ("=",) else 2
        else:
            kept.append(tokens[index])
            index += 1
    return tuple(kept)


def _options(tokens: Tokens) -> dict[str, str]:
    """Engine, character set, collation and comment out of a list of table options."""
    found: dict[str, str] = {}
    words = _words(tokens)
    index = 0
    while index < len(tokens):
        name, size = "", 1
        if words[index] in ("ENGINE", "COLLATE", "COMMENT", "CHARSET"):
            name = {"COLLATE": "collation"}.get(words[index], words[index].lower())
        elif words[index : index + 2] == ("CHARACTER", "SET"):
            name, size = "charset", 2
        index += size
        if name:
            index += words[index : index + 1] == ("=",)
            if index >= len(tokens) or tokens[index].kind == "punct":
                raise _Unread("unsupported-syntax", name)
            found[name] = tokens[index].value
            index += 1
    return found


def _key_columns(items: list[exp.Expression]) -> tuple[tuple[str, ...], bool]:
    names: list[str] = []
    expression = False
    for item in items:
        while isinstance(item, (exp.Ordered, exp.ColumnPrefix)):
            item = item.this
        if isinstance(item, exp.Column) and not item.table:
            names.append(item.name)
        elif isinstance(item, exp.Identifier):
            names.append(item.name)
        else:
            expression = True
    return tuple(names), expression


class MySqlDdlReader:
    name = f"mysql-ddl/1 sqlglot/{PINNED}"

    def __init__(self) -> None:
        if sqlglot.__version__ != PINNED:
            raise RuntimeError(f"sqlglot {PINNED} is required, found {sqlglot.__version__}")
        # Its fallback warnings quote the statement, which may hold data values.
        logging.getLogger("sqlglot").setLevel(logging.CRITICAL)

    def read(self, source: str, file: str, text: str) -> FileDdl:
        starts = line_starts(text)
        statements: list[Statement] = []
        for raw in split(text):
            statements += _StatementReader(source, file, starts, raw).read()
        words = ["", *spoken(pieces(text))]
        return FileDdl(tuple(statements), sum(words[at - 1] != "SHOW" for at in phrases(words, "CREATE TABLE")))


class StatementBase:
    """One statement as it is read: its place, what could not be read of it, and what is made of it."""

    extra: dict[str, object] = {}  # what a dialect adds to every statement it makes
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
        return Place(
            self.file, bisect_right(self.starts, first.start), bisect_right(self.starts, last.end - 1), self.source
        )

    def made(self, action: str, **more: object) -> Statement:
        values: dict[str, object] = {"table": self.table, "gaps": tuple(self.gaps), "kind": self.kind, **self.extra}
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
        raise NotImplementedError


class _StatementReader(StatementBase):
    def _after_exists(self, index: int) -> tuple[int, bool]:
        for words in (("IF", "NOT", "EXISTS"), ("IF", "EXISTS")):
            if self.words[index : index + len(words)] == words:
                return index + len(words), True
        return index, False

    def _dispatch(self) -> list[Statement]:
        w = self.words
        if w[0] == "USE":
            self.kind = "USE"
            return [self.made("use", name=_only(self.tokens, 1))]
        if w[:1] in (("CREATE",), ("DROP",)) and w[1:2] in (("DATABASE",), ("SCHEMA",)):
            index, exists = self._after_exists(2)
            return [self.made(f"{w[0].lower()}-schema", name=_name(self.tokens, index), if_exists=exists)]
        if w[:2] == ("CREATE", "TABLE"):
            return self._create()
        if w[:2] in (("DROP", "TABLE"), ("DROP", "TABLES")):
            index, exists = self._after_exists(2)
            return self._each(index, "drop", if_exists=exists)
        if w[:2] == ("ALTER", "TABLE"):
            return self._alter(2)
        if w[:3] in (("ALTER", "IGNORE", "TABLE"), ("ALTER", "ONLINE", "TABLE")):
            return self._alter(3)
        if w[:2] in (("RENAME", "TABLE"), ("RENAME", "TABLES")):
            return self._each(2, "rename")
        if w[:2] == ("DROP", "INDEX"):
            if w[3:4] != ("ON",):
                raise _Unread("unsupported-syntax")
            self.table, _ = _table_name(self.tokens, 4)
            return [self.made("alter", changes=(DropKey(_name(self.tokens, 2)),))]
        if w[0] == "CREATE" and "INDEX" in w[1:3]:
            return self._create_index()
        return self._not_structure()

    def _not_structure(self) -> list[Statement]:
        w = self.words
        if w[0] in _DATA:
            self.kind = w[0]
            return [self.made("skipped")]
        if w[:2] in (("CREATE", "TEMPORARY"), ("DROP", "TEMPORARY")):
            return [self.made("skipped")]
        if w[0] == "SOURCE":  # client command that runs another file
            raise _Unread("includes-file")
        if w[0] in ("CREATE", "ALTER", "DROP"):
            found = next((x for x in w[1:12] if x in _OBJECTS or x in ("DATABASE", "SCHEMA")), "")
            if not found:
                raise _Unread("unsupported-statement")
            self.kind = f"{w[0]} {found}"
        elif w[0] in _OTHER:
            self.kind = w[0]
        else:
            self.kind = ""  # may be any text, so it is not repeated
            raise _Unread("unsupported-statement")
        said = list(inside(self.tokens[1:], pieces))
        if phrases([t.upper for t in said], *DDL_PHRASES):
            self.gap(self.tokens, _Unread("dynamic-ddl"))
            return [self.made("unread", mentions=frozenset(t.value for t in said if t.kind in ("word", "name")))]
        return [self.made("skipped")]

    def _each(self, index: int, action: str, **more: object) -> list[Statement]:
        found = []
        for item in split_items(self.tokens[index:]):
            self.table, after = _table_name(item, 0)
            if action == "rename":
                if _words(item[after : after + 1]) != ("TO",):
                    raise _Unread("unsupported-syntax")
                target, after = _table_name(item, after + 1)
                more["target"] = target
            if any(x not in ("RESTRICT", "CASCADE") for x in _words(item[after:])):
                raise _Unread("unsupported-syntax")
            found.append(self.made(action, **more))
        return found

    # CREATE

    def _create(self) -> list[Statement]:
        index, exists = self._after_exists(2)
        self.table, index = _table_name(self.tokens, index)
        rest = self.tokens[index:]
        words = _words(rest)
        if words[:1] == ("LIKE",) or words[:2] == ("(", "LIKE"):
            target, _ = _table_name(rest, 1 if words[0] == "LIKE" else 2)
            return [self.made("like", target=target, if_exists=exists)]
        end = closing(rest, 0) if words[:1] == ("(",) else None
        changes: list[Action] = []
        tail = rest
        if end is not None and words[1] not in ("SELECT", "WITH", "(", ")"):
            for item in split_items(rest[1:end]):
                changes += self._definition(item)
            tail = rest[end + 1 :]
        tail_words = _words(tail)
        if "PARTITION" in tail_words:
            tail = tail[: tail_words.index("PARTITION")]
        changes.append(SetOptions(_options(tail)))
        if {"SELECT", "AS", "WITH", "VALUES"} & set(_words(tail)) or not changes[:-1]:
            if not self.gaps:
                self.gap(self.tokens, _Unread("columns-from-query"))
        changes.sort(key=lambda c: _RANK.get(type(c), 2))
        return [self.made("create", changes=tuple(changes), if_exists=exists)]

    def _definition(self, item: Tokens, after_allowed: bool = False) -> list[Action]:
        """One column or key; what cannot be read is recorded as a gap and left out."""
        try:
            if item and item[0].upper in _KEY_WORDS:
                return self._key(item)
            item, after = _position(item) if after_allowed else (item, None)
            column, extra = self._column(item)
            return [AddColumn(column, after), *extra]
        except _Unread as unread:
            self.gap(item, unread, item[0].value if item and item[0].kind == "name" else "")
            return []

    def _column(self, item: Tokens) -> tuple[Column, list[Action]]:
        name = _name(item, 0)
        try:
            type_text, size = _type(item[1:])
            rest = _render(_without_dropped(item[1 + size :]))
            parsed = _parse_item(f"c INT {rest}")
            if not isinstance(parsed, exp.ColumnDef) or parsed.name != "c":
                raise _Unread("unsupported-syntax")
        except _Unread as unread:
            raise _Unread(unread.reason, name) from None
        place = self._place(item)
        facts: dict[str, object] = {}
        extra: list[Action] = []
        if type_text == "timestamp" or type_text.startswith("timestamp("):
            facts["nullable"] = None
        if type_text == "serial":  # alias of BIGINT UNSIGNED NOT NULL AUTO_INCREMENT UNIQUE
            facts.update(nullable=False, auto_increment=True)
            extra.append(AddKey(Key("unique", "", (name,), place)))
        for constraint in parsed.constraints:
            kind = constraint.kind
            if isinstance(kind, exp.NotNullColumnConstraint):
                facts["nullable"] = bool(kind.args.get("allow_null"))
            elif isinstance(kind, exp.DefaultColumnConstraint):
                facts["has_default"] = not isinstance(kind.this, exp.Null)
            elif isinstance(kind, exp.AutoIncrementColumnConstraint):
                facts["auto_increment"] = True
            elif isinstance(kind, exp.ComputedColumnConstraint):
                facts["generated"] = True
            elif isinstance(kind, exp.CharacterSetColumnConstraint):
                facts["charset"] = kind.this.name
            elif isinstance(kind, exp.CollateColumnConstraint):
                facts["collation"] = kind.this.name
            elif isinstance(kind, exp.CommentColumnConstraint):
                facts["comment"] = self._comment(item)
            elif isinstance(kind, exp.PrimaryKeyColumnConstraint):
                extra.append(AddKey(Key("primary", "PRIMARY", (name,), place)))
            elif isinstance(kind, exp.UniqueColumnConstraint):
                extra.append(AddKey(Key("unique", "", (name,), place)))
            elif isinstance(kind, exp.Reference):
                # Ignored by the server before 9.0 and enforced since: the version decides.
                self.gap(item, _Unread("inline-reference", name))
            elif not isinstance(kind, _IGNORED_CONSTRAINTS):
                raise _Unread("unsupported-syntax", name)
        return Column(name, type_text, place, **facts), extra  # type: ignore[arg-type]

    @staticmethod
    def _comment(item: Tokens) -> str:
        words = _words(item)
        for index in range(len(item) - 1, 1, -1):
            if item[index].kind == "string" and words[index - 1] == "COMMENT":
                return item[index].value
        return ""

    def _key(self, item: Tokens) -> list[Action]:
        words = _words(item)
        place = self._place(item)
        symbol, start = "", 0
        if words[0] == "CONSTRAINT":
            start = 1
            if words[1:2] and words[1] not in _KEY_WORDS:
                symbol, start = _name(item, 1), 2
        body, kind = item[start:], (words[start : start + 1] or ("",))[0]
        if kind == "CHECK":
            return [AddKey(Key("check", symbol, (), place))] if symbol else []
        opening = next((i for i, t in enumerate(body) if t.upper == "("), None)
        end = closing(body, opening) if opening is not None else None
        if opening is None or end is None:
            raise _Unread("unsupported-syntax", symbol)
        if kind == "FOREIGN":
            parsed = _parse_item(_render(body))
            reference = parsed.args.get("reference") if isinstance(parsed, exp.ForeignKey) else None
            if reference is None:
                raise _Unread("unsupported-syntax", symbol)
            target, names = reference.this, []
            if isinstance(target, exp.Schema):
                target, names = target.this, [e.name for e in target.expressions]
            index_name = parsed.this.name if isinstance(parsed.this, exp.Identifier) else ""
            own = tuple(e.name for e in parsed.expressions)
            return [AddForeignKey(ForeignKey(symbol, own, target.db, target.name, tuple(names), place, index_name))]
        head = body[:opening]
        if "USING" in _words(head):
            head = head[: _words(head).index("USING")]
        parsed = _parse_item(f"{_render(head)} {_render(body[opening : end + 1])}")
        columns: list[exp.Expression] = parsed.expressions
        named = parsed.this
        if isinstance(parsed, exp.UniqueColumnConstraint) and isinstance(named, exp.Schema):
            columns, named = named.expressions, named.this
        elif not isinstance(parsed, (exp.IndexColumnConstraint, exp.PrimaryKey)):
            raise _Unread("unsupported-syntax", symbol)
        names_read, expression = _key_columns(columns)
        name = "PRIMARY" if kind == "PRIMARY" else named.name if isinstance(named, exp.Identifier) else symbol
        label = {"PRIMARY": "primary", "UNIQUE": "unique", "FULLTEXT": "fulltext", "SPATIAL": "spatial"}
        return [AddKey(Key(label.get(kind, "index"), name, names_read, place, expression))]

    def _create_index(self) -> list[Statement]:
        index = self.words.index("INDEX")
        self.kind = "CREATE INDEX"
        name = self.tokens[index + 1 : index + 2]
        if "ON" not in self.words[index + 2 : index + 5]:
            raise _Unread("unsupported-syntax")
        on = self.words.index("ON", index + 2)
        self.table, after = _table_name(self.tokens, on + 1)
        return [self.made("alter", changes=tuple(self._key(self.tokens[1 : index + 1] + name + self.tokens[after:])))]

    # ALTER

    def _alter(self, index: int) -> list[Statement]:
        self.table, index = _table_name(self.tokens, index)
        changes: list[Action] = []
        for item in split_items(self.tokens[index:]):
            try:
                changes += self._action(item)
            except _Unread as unread:
                self.gap(item, unread)
        changes.sort(key=lambda c: _RANK.get(type(c), 2))
        return [self.made("alter", changes=tuple(changes))]

    def _action(self, item: Tokens) -> list[Action]:
        w = _words(item)
        verb, second = (w + ("", ""))[:2]
        if verb in ("ADD", "MODIFY", "CHANGE", "DROP", "ALTER") and second == "COLUMN":
            item, w = item[:1] + item[2:], w[:1] + w[2:]
            second = (w + ("", ""))[1]
        if verb == "ADD":
            if second == "PARTITION":
                return []
            if second == "(":
                end = closing(item, 1)
                if end != len(item) - 1:
                    raise _Unread("unsupported-syntax")
                return [c for part in split_items(item[2:end]) for c in self._definition(part)]
            return self._definition(item[1:], after_allowed=True)
        if verb in ("MODIFY", "CHANGE"):
            old = _name(item, 1)
            definition, after = _position(item[1:] if verb == "MODIFY" else item[2:])
            column, extra = self._column(definition)
            return [ChangeColumn(old, column, after), *extra]
        if verb == "DROP":
            if second == "PARTITION":
                return []
            if w[1:3] == ("PRIMARY", "KEY"):
                return [DropKey("PRIMARY")]
            if w[1:3] == ("FOREIGN", "KEY"):
                return [DropForeignKey(_only(item, 3))]
            if second in ("INDEX", "KEY"):
                return [DropKey(_only(item, 2))]
            if second in ("CONSTRAINT", "CHECK"):
                return [DropConstraint(_only(item, 2))]
            return [DropColumn(_only(item, 1))]
        if verb == "ALTER":
            if second in ("INDEX", "CHECK", "CONSTRAINT") or w[2:4] in (("SET", "VISIBLE"), ("SET", "INVISIBLE")):
                return []
            if w[2:4] == ("SET", "DEFAULT"):
                return [ColumnDefault(_name(item, 1), w[4:] != ("NULL",))]
            if w[2:] == ("DROP", "DEFAULT"):
                return [ColumnDefault(_name(item, 1), False)]
            raise _Unread("unsupported-syntax")
        if verb == "RENAME":
            if second in ("COLUMN", "INDEX", "KEY") and w[3:4] == ("TO",):
                made = RenameColumn if second == "COLUMN" else RenameKey
                return [made(_name(item, 2), _only(item, 4))]
            target, end = _table_name(item, 2 if second in ("TO", "AS", "=") else 1)
            if end != len(item):
                raise _Unread("unsupported-syntax")
            return [RenameTo(target)]
        if w[:2] == ("CONVERT", "TO"):
            return [ConvertCharset(_options(item[2:]))]
        if verb in _OPTIONS or verb in _IGNORED_ACTIONS:
            return [SetOptions(_options(item))]
        raise _Unread("unsupported-action")
