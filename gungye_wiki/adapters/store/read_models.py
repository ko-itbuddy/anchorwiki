"""What a read names in its statements: the rows with names in place of numbers, and the tables that a build fills.

The columns come from `every_column`. `models.py`, with keys, rules and indexes, is what writes need: a question does not load it.
"""

from __future__ import annotations

from typing import Any

import peewee as pw

from gungye_wiki.adapters.store import built_tables as built
from gungye_wiki.domain.model import INT_COLUMNS, JSON_COLUMNS, SIDE_SPECS, TABLE_ORDER, every_column

_NUMBERS = frozenset({"uid", "elsewhere", *INT_COLUMNS})


def stored_columns(table: str) -> tuple[str, ...]:
    return tuple(c for c in every_column(table) if c not in JSON_COLUMNS)


def _seen(table: str, *columns: str) -> Any:
    held: dict[str, pw.Field] = {c: pw.IntegerField() if c in _NUMBERS else pw.TextField() for c in columns}
    return type(table, (pw.Model,), {**held, "Meta": type("Meta", (), {"table_name": table, "legacy_table_names": False, "primary_key": False})})


# By the name in `TABLE_SPECS`; where the stored rows hold numbers it is a view. `cols` gives the normalized columns on the core view.
VIEW: dict[str, Any] = {table: _seen(table, "uid", *stored_columns(table)) for table in TABLE_ORDER}
NODE, CHUNK, CONCEPT = VIEW["node"], VIEW["chunk"], VIEW["concept"]
EDGE_ROW: Any = _seen("edge_row", "uid", "src", "rel", "dst", "origin", "confidence")
CONCEPT_REL_ROW: Any = _seen("concept_rel_row", "uid", "src", "rel", "dst", "evidence", "confidence")
CHUNK_LOCATOR: Any = _seen("chunk_locator", "chunk_uid", "doc_id", "path")
ITEM: Any = _seen("item", "uid", "row_key")
ROW_TIME: Any = _seen("row_time", "uid", "created_at", "updated_at", "elsewhere")
NOTE: Any = _seen("note", *SIDE_SPECS["note"][0])
DUMP_FILE: Any = _seen("dump_file", "name", "size", "mtime_ns", "ctime_ns", "inode", "blob", "seen_ns")
REFUSED_ROW: Any = _seen("refused_row", "tbl", "row_key", "seq", "uid", "reason")
REFUSED_ROW_FIELD: Any = _seen("refused_row_field", "tbl", "row_key", "seq", "field", "val_type", "val_text", "val_int", "val_real")
SCHEMA: Any = _seen("sqlite_schema", "type", "name", "sql")  # what SQLite itself says of a file

# The models that a build writes through, as any type: the stubs of Peewee know no column of them.
BUILD_INFO: Any = built.BUILD_INFO
TERM_RULE: Any = built.TERM_RULE
NODE_ATTR: Any = built.NODE_ATTR
NODE_SOURCE: Any = built.NODE_SOURCE
NODE_REVIEW: Any = built.NODE_REVIEW
NODE_TYPE: Any = built.VOCAB_NODE_TYPE
CHUNK_NODE_RULE: Any = built.CHUNK_NODE_RULE
NODE_NAME: Any = built.NODE_NAME
CONCEPT_NAME: Any = built.CONCEPT_NAME
KNOWN_WORD: Any = built.KNOWN_WORD
WORD_PAIR: Any = built.WORD_PAIR
DOCUMENT: Any = built.DOCUMENT
DOCUMENT_LETTERS: Any = built.DOCUMENT_LETTERS
NODE_FTS: Any = built.NODE_FTS
SAID_FTS: Any = built.SAID_FTS
CHUNK_FTS: Any = built.CHUNK_FTS
NODE_FTS_KEY: Any = built.NODE_FTS_KEY
CHUNK_FTS_KEY: Any = built.CHUNK_FTS_KEY


def cols(table: str) -> list[Any]:
    """The core columns of a table/view (excludes `*_json`, hydrated from normalized child tables)."""
    return [getattr(VIEW[table], c) for c in stored_columns(table)]
