"""The texts of passages that the database of this computer has and the files need not say.

A row of `chunk` whose `text` is None says nothing of its text. Where rows come in, such a one gets the text that the database holds under
the same id: the id is made of the text, so it is that one. A passage of a file that is closed by its name gets none. What nobody holds is NULL then, which means missing, never empty."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from typing import Any

from gungye_wiki.adapters.store.opened import ask_chunked
from gungye_wiki.domain.model import TABLE_ORDER, Rows
from gungye_wiki.domain.not_seen import closed_passage

Row = dict[str, Any]
TABLE, COLUMN = "chunk", "text"


def with_texts(rows: Rows, held: Mapping[str, str]) -> Rows:
    """The same rows; those of passages without a text have the one that is held under their id."""
    if not held:
        return rows
    return Rows.in_order({t: [with_text(row, held) for row in rows.table(t)] if t == TABLE else rows.table(t) for t in TABLE_ORDER})


def with_text(row: Row, held: Mapping[str, str]) -> Row:
    if row[COLUMN] is not None or row["chunk_id"] not in held or closed_passage(row):
        return row
    return {**row, COLUMN: held[row["chunk_id"]]}


def held_texts(conn: sqlite3.Connection, rows: list[Row]) -> dict[str, str]:
    """Id -> text, for those of these passages that bring none. The database may be one that another version of this program made."""
    wanted = {row["chunk_id"] for row in rows if row[COLUMN] is None}
    if not wanted or not has_columns(conn, "chunk_row", "chunk_id", COLUMN):
        return {}
    from gungye_wiki.adapters.store.models import MODELS

    chunk: Any = MODELS[TABLE]
    return dict(ask_chunked(conn, sorted(wanted), lambda ids: chunk.select(chunk.chunk_id, chunk.text).where(chunk.chunk_id.in_(ids) & chunk.text.is_null(False))))


def has_columns(conn: sqlite3.Connection, table: str, *columns: str) -> bool:
    return {*columns} <= {name for _, name, *_ in conn.execute(f'PRAGMA table_info("{table}")')}
