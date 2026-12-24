"""The texts of passages that the database of this computer has and the files need not say.

A row of `chunk` whose `text` is None says nothing of its text. Where rows come in, such a one gets the text that the database holds under
the same id: the id is made of the text, so it is that one. What nobody holds is NULL then, which means missing, never empty."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from typing import Any

from kagkit.adapters.store.opened import among, ask
from kagkit.domain.model import TABLE_ORDER, Rows

Row = dict[str, Any]
TABLE, COLUMN = "chunk", "text"


def with_texts(rows: Rows, held: Mapping[str, str]) -> Rows:
    """The same rows; those of passages without a text have the one that is held under their id."""
    if not held:
        return rows
    return Rows.in_order({t: [with_text(row, held) for row in rows.table(t)] if t == TABLE else rows.table(t) for t in TABLE_ORDER})


def with_text(row: Row, held: Mapping[str, str]) -> Row:
    return {**row, COLUMN: held[row["chunk_id"]]} if row[COLUMN] is None and row["chunk_id"] in held else row


def held_texts(conn: sqlite3.Connection, rows: list[Row]) -> dict[str, str]:
    """Id -> text, for those of these passages that bring none. The database may be one that another version of this program made."""
    wanted = {row["chunk_id"] for row in rows if row[COLUMN] is None}
    if not wanted or not has_columns(conn, "chunk_row", "chunk_id", COLUMN):
        return {}
    from kagkit.adapters.store.models import MODELS

    chunk: Any = MODELS[TABLE]
    return dict(ask(conn, chunk.select(chunk.chunk_id, chunk.text).where(chunk.chunk_id.in_(among(sorted(wanted))) & chunk.text.is_null(False))).fetchall())


def has_columns(conn: sqlite3.Connection, table: str, *columns: str) -> bool:
    there = conn.execute("SELECT count(*) FROM pragma_table_info(?) WHERE name IN (SELECT value FROM json_each(?))", (table, json.dumps(columns)))
    return bool(there.fetchone()[0] == len(columns))
