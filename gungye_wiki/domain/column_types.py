"""Which column types the database brings itself. Any other one may be a domain, and a domain can refuse NULL."""

from __future__ import annotations

from dataclasses import replace

from gungye_wiki.domain.db_schema import Column, Table

_OWN = frozenset("""bigint int8 bigserial serial8 bit varbit boolean bool box bytea char character varchar bpchar cidr circle date double float float4 float8 real
    inet integer int int2 int4 interval json jsonb line lseg macaddr macaddr8 money numeric decimal dec path pg_lsn point polygon smallint smallserial serial2
    serial serial4 text time timetz timestamp timestamptz tsquery tsvector uuid xml name oid tinyint mediumint fixed datetime year binary varbinary tinyblob
    blob mediumblob longblob tinytext mediumtext longtext enum set geometry linestring multipoint multilinestring multipolygon geometrycollection national
    nchar nvarchar long string increments bigincrements hstore citext ltree vector""".split())
UNKNOWN = "unknown"


def first_word(kind: str) -> str:
    """`VARCHAR(40)` -> varchar, `app.short_name[]` -> short_name"""
    return kind.lower().replace('"', "").partition("(")[0].partition("[")[0].strip().partition(" ")[0].rpartition(".")[2]


def is_own(kind: str) -> bool:
    return first_word(kind) in _OWN


def key_may_be_empty(kind: str) -> bool:
    """SQLite: a key takes NULL unless NOT NULL is written beside it; only `INTEGER PRIMARY KEY` is the number of the row."""
    return first_word(kind) != "integer"


def as_far_as_known(table: Table, sqlite: bool = False) -> list[Column]:
    """The columns for a reader of statements. Whether one takes NULL is open when a CHECK or a type that nobody read may refuse it, and for a key
    when the code names SQLite."""
    checked = {name.lower() for key in table.keys if key.kind == "check" for name in key.columns}
    every = any(key.kind == "check" and not key.columns for key in table.keys)
    keys = {name.lower() for key in table.keys if sqlite and key.kind == "primary" for name in key.columns}
    return [replace(c, nullable=None) if c.nullable and (every or c.name.lower() in checked or not is_own(c.type))
            or c.name.lower() in keys and key_may_be_empty(c.type) else c for c in table.columns]
