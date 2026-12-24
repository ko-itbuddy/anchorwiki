"""Texts of passages into the database of this computer, and what is remembered of those that could not be found. No file says any of it."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Mapping
from typing import Any

from kagkit.adapters.store.file_tables import RefusedRow, TextTried
from kagkit.adapters.store.import_files import FileImport
from kagkit.adapters.store.living import end_rows, put_sum
from kagkit.adapters.store.opened import ask
from kagkit.adapters.store.read_models import CHUNK, cols
from kagkit.adapters.store.refused import refused_in
from kagkit.adapters.store.rows import Writing, put, take
from kagkit.adapters.store.stored_text import unquoted
from kagkit.adapters.store.sync import Change, apply
from kagkit.domain.model import TABLE_SPECS, row_pk_tuple
from kagkit.ports.rows import Tried


def keep(way: FileImport, texts: Mapping[str, str], tried: Collection[Tried]) -> int:
    """`TextKeeper.keep_texts`, in a transaction of its own. The caller has a lock of the files, shared or not."""
    if empty := sorted(key for key, text in texts.items() if not text):
        raise ValueError(f"an empty text is none: {', '.join(empty)}")
    with unquoted(way.database.path):
        unit, db = way.begin()
        with unit:
            count = _put_texts(db, way, texts) + _put_beside(db, texts)
            put(db, TextTried, ((t.source, t.state, t.reason, t.count) for t in tried))
            take(db, TextTried, {t.source for t in tried_in(db.connection())} - _sources_without(db.connection()))
            put_sum(db.connection())
            done = way.database.ready(unit, db)
        with done:
            return count


def _put_texts(db: Writing, way: FileImport, texts: Mapping[str, str]) -> int:
    missing = ask(db.connection(), CHUNK.select(CHUNK.uid, *cols("chunk")).where(CHUNK.text.is_null())).fetchall()
    rows = {uid: dict(zip(TABLE_SPECS["chunk"][0], line)) for uid, *line in missing}
    change = Change(rows={"chunk": {uid: {**row, "text": texts[row["chunk_id"]]} for uid, row in rows.items() if row["chunk_id"] in texts}})
    if len(change):
        apply(db, way.database.pack, change)
        end_rows(db, False)
    return len(change)


def _put_beside(db: Writing, texts: Mapping[str, str]) -> int:
    """Those of passages that are refused."""
    found = [r.row for r in refused_in(db.connection(), ["chunk"]) if r.row["text"] is None and r.row["chunk_id"] in texts]
    refused: Any = RefusedRow
    for row in found:
        own = (refused.tbl == "chunk") & (refused.key == json.dumps(row_pk_tuple("chunk", row)))
        refused.update({refused.held: json.dumps({**row, "text": texts[row["chunk_id"]]})}).where(own).execute(db)
    return len(found)


def _sources_without(conn: sqlite3.Connection) -> set[str]:
    beside = {r.row["source"] for r in refused_in(conn, ["chunk"]) if r.row["text"] is None}
    return {source for (source,) in ask(conn, CHUNK.select(CHUNK.source).where(CHUNK.text.is_null()).distinct())} | beside


def tried_in(conn: sqlite3.Connection) -> list[Tried]:
    held: Any = TextTried
    return [Tried(*line) for line in ask(conn, held.select(held.source, held.state, held.reason, held.count).order_by(held.source))]
