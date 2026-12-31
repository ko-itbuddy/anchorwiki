"""Texts of passages into the database of this computer, and what is remembered of those that could not be found. No file says any of it."""

from __future__ import annotations

import sqlite3
from collections.abc import Collection, Mapping
from typing import Any

from gungye_wiki.adapters.store.file_tables import RefusedRowField, TextTried
from gungye_wiki.adapters.store.import_files import FileImport
from gungye_wiki.adapters.store.living import end_rows, put_sum
from gungye_wiki.adapters.store.opened import ask, numbered
from gungye_wiki.adapters.store.read_models import CHUNK
from gungye_wiki.adapters.store.refused import refused_in
from gungye_wiki.adapters.store.rows import Writing, put, take
from gungye_wiki.adapters.store.stored_text import unquoted
from gungye_wiki.adapters.store.sync import Change, apply
from gungye_wiki.domain.model import row_pk_tuple
from gungye_wiki.domain.row_hash import KEY_SEP
from gungye_wiki.ports.rows import Tried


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
    rows = numbered(db.connection(), "chunk", CHUNK.text.is_null())
    change = Change(rows={"chunk": {uid: {**row, "text": texts[row["chunk_id"]]} for uid, row in rows.items() if row["chunk_id"] in texts}})
    if len(change):
        apply(db, way.database.pack, change)
        end_rows(db, False)
    return len(change)


def _put_beside(db: Writing, texts: Mapping[str, str]) -> int:
    """Those of passages that are refused."""
    from gungye_wiki.adapters.store.opened import ask
    from gungye_wiki.adapters.store.read_models import REFUSED_ROW
    from gungye_wiki.adapters.store.rows import add

    conn = db.connection()
    found = [r for r in refused_in(conn, ["chunk"]) if r.row.get("text") is None and r.row["chunk_id"] in texts]
    if not found:
        return 0
    seq_by = {
        (str(rk), int(uid)): int(seq)
        for rk, seq, uid in ask(conn, REFUSED_ROW.select(REFUSED_ROW.row_key, REFUSED_ROW.seq, REFUSED_ROW.uid).where(REFUSED_ROW.tbl == "chunk"))
    }
    rows: list[tuple[str, str, int, str, str, str | None, int | None, float | None]] = []
    for ref in found:
        rk = KEY_SEP.join(str(p) for p in row_pk_tuple("chunk", ref.row))
        seq = seq_by.get((rk, ref.uid), 0)
        RefusedRowField.delete().where(
            (RefusedRowField.tbl == "chunk")
            & (RefusedRowField.row_key == rk)
            & (RefusedRowField.seq == seq)
            & (RefusedRowField.field == "text")
        ).execute(db)
        rows.append(("chunk", rk, seq, "text", "str", texts[ref.row["chunk_id"]], None, None))
    add(db, RefusedRowField, rows)
    return len(found)


def _sources_without(conn: sqlite3.Connection) -> set[str]:
    beside = {r.row["source"] for r in refused_in(conn, ["chunk"]) if r.row["text"] is None}
    return {source for (source,) in ask(conn, CHUNK.select(CHUNK.source).where(CHUNK.text.is_null()).distinct())} | beside


def tried_in(conn: sqlite3.Connection) -> list[Tried]:
    held: Any = TextTried
    return [Tried(*line) for line in ask(conn, held.select(held.source, held.state, held.reason, held.count).order_by(held.source))]
