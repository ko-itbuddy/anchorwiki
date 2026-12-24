"""Rows of the SQL files that a rule refuses: they stand beside the tables, whole, each with what is wrong with it.

Every check of the database stays on. A row that it refuses, and every row that refers to such a one, goes into `refused_row`. Whoever
reads all rows gets these too, and they go back into the files at their place, so no row is lost for being wrong."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Iterable, Mapping
from typing import TYPE_CHECKING, Any, NamedTuple

from kagkit.domain import faults
from kagkit.domain.model import TABLE_ORDER, Rows, row_pk_tuple
from kagkit.domain.pack_schema import Pack
from kagkit.domain.row_hash import key_as_said
from kagkit.domain.row_time import TIMED_TABLES
from kagkit.domain.row_uids import key_of
from kagkit.domain.stored_tables import NAMED, REFERENCES

if TYPE_CHECKING:
    from kagkit.adapters.store.rows import Writing

Row = dict[str, Any]
Key = tuple[str, tuple[Any, ...]]


class Refused(NamedTuple):
    table: str
    row: Row
    uid: int
    reason: str


def refused_in(conn: sqlite3.Connection, tables: Collection[str] = TABLE_ORDER) -> list[Refused]:
    """In the order of table and key. A question asks for them each time, so it needs no Peewee."""
    found = conn.execute("SELECT tbl, held, uid, reason FROM refused_row WHERE tbl IN (SELECT value FROM json_each(?))", (json.dumps(list(tables)),))
    return sorted((Refused(table, json.loads(held), uid, reason) for table, held, uid, reason in found), key=lambda r: (r.table, row_pk_tuple(r.table, r.row)))


def any_refused(conn: sqlite3.Connection) -> bool:
    asked = "SELECT 1 FROM refused_row WHERE tbl IN (SELECT value FROM json_each(?)) LIMIT 1"
    return conn.execute(asked, (json.dumps(TABLE_ORDER),)).fetchone() is not None


def refused_texts(conn: sqlite3.Connection, passages: Iterable[Row]) -> dict[str, str]:
    """`local_text.held_texts`, of the passages that are refused."""
    from kagkit.adapters.store.local_text import has_columns

    wanted = {row["chunk_id"] for row in passages if row["text"] is None}
    if not wanted or not has_columns(conn, "refused_row", "tbl", "held", "uid", "reason"):
        return {}
    return {r.row["chunk_id"]: r.row["text"] for r in refused_in(conn, ["chunk"]) if r.row["chunk_id"] in wanted and r.row["text"] is not None}


def put_refused(db: Writing, refused: Iterable[Refused]) -> None:
    from kagkit.adapters.store.file_tables import RefusedRow
    from kagkit.adapters.store.rows import add

    add(db, RefusedRow, ((r.table, json.dumps(row_pk_tuple(r.table, r.row)), r.uid, json.dumps(r.row), r.reason) for r in refused))


def with_refused(table: str, rows: list[Row], refused: Iterable[Refused]) -> list[Row]:
    return sorted([*rows, *(r.row for r in refused)], key=lambda row: row_pk_tuple(table, row))


def parted(rows: Rows, pack: Pack, uids: Mapping[Any, int]) -> tuple[Rows, list[Refused]]:
    """The rows that keep every rule together, and all others."""
    from kagkit.adapters.store.sqlite_store import refusal_of

    reasons: dict[Key, str] = {}
    left = rows
    while (found := refusal_of(left, pack, uids)) is not None:
        new: dict[Key, str] = {}
        for key, said in zip(found.keys, found.every, strict=True):
            new[key] = f"{new[key]} {said}" if key in new else said
        new = {**_that_refer_to(new, left), **new}
        reasons |= new
        left = Rows.in_order({t: [row for row in left.table(t) if key_of(t, row) not in new] for t in TABLE_ORDER})
    every = ((t, row, key_of(t, row)) for t in TABLE_ORDER for row in rows.table(t))
    return left, [Refused(t, row, uids[key], reasons[key]) for t, row, key in every if key in reasons]


def _that_refer_to(gone: Collection[Key], rows: Rows) -> dict[Key, str]:
    """The rows that name one of these, or one that does, with what is wrong with them then."""
    who: dict[tuple[str, Any], list[tuple[str, Row, str]]] = {}
    names: dict[Key, list[tuple[str, Any]]] = {}
    for table in TABLE_ORDER:
        for row in rows.table(table):
            names[key_of(table, row)] = [
                *([(table, row[NAMED[table]])] if table in NAMED else []), *([("item", key_as_said(table, row))] if table in TIMED_TABLES else [])]
            for column, (kind, _) in REFERENCES.get(table, {}).items():
                who.setdefault((kind, row[column]), []).append((table, row, column))
    found: dict[Key, str] = {}
    waiting = list(gone)
    while waiting:
        for name in names[waiting.pop()]:
            for table, row, column in who.get(name, ()):
                if (key := key_of(table, row)) not in found and key not in gone:
                    found[key] = faults.names_refused(table, row, column)
                    waiting.append(key)
    return found
