"""Rows of the SQL files that a rule refuses: they stand beside the tables, whole, each with what is wrong with it.

Every check of the database stays on. A row that it refuses, and every row that refers to such a one, goes into `refused_row`. Whoever
reads all rows gets these too, and they go back into the files at their place, so no row is lost for being wrong."""

from __future__ import annotations

import sqlite3
from collections.abc import Collection, Iterable, Mapping
from typing import TYPE_CHECKING, Any, NamedTuple

from gungye_wiki.adapters.store.opened import ask_in_cached
from gungye_wiki.domain import faults
from gungye_wiki.domain.model import TABLE_ORDER, Rows, row_pk_tuple
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.row_hash import KEY_SEP, key_as_said
from gungye_wiki.domain.row_time import TIMED_TABLES
from gungye_wiki.domain.row_uids import key_of
from gungye_wiki.domain.stored_tables import NAMED, REFERENCES

if TYPE_CHECKING:
    from gungye_wiki.adapters.store.rows import Writing

Row = dict[str, Any]
Key = tuple[str, tuple[Any, ...]]


class Refused(NamedTuple):
    table: str
    row: Row
    uid: int
    reason: str


def _encode_val(val: Any) -> tuple[str, str | None, int | None, float | None]:
    if val is None:
        return "null", None, None, None
    if isinstance(val, bool):
        return "bool", None, int(val), None
    if isinstance(val, int):
        return "int", None, val, None
    if isinstance(val, float):
        return "float", None, None, val
    if isinstance(val, str):
        return "str", val, None, None
    raise TypeError(f"unsupported scalar value for refused row field: {type(val).__name__}")


def _decode_val(val_type: str, val_text: str | None, val_int: int | None, val_real: float | None) -> Any:
    if val_type == "null":
        return None
    if val_type == "bool":
        return bool(val_int)
    if val_type == "int":
        return val_int
    if val_type == "float":
        return val_real
    return val_text if val_text is not None else ""


def refused_in(conn: sqlite3.Connection, tables: Collection[str] = TABLE_ORDER) -> list[Refused]:
    """In the order of table and key."""
    table_list = sorted(set(tables))
    found = ask_in_cached(conn, "refused_row", ("tbl", "row_key", "seq", "uid", "reason"), "tbl", table_list)
    if not found:
        return []
    held_map: dict[tuple[str, str, int], Row] = {}
    field_rows = ask_in_cached(
        conn,
        "refused_row_field",
        ("tbl", "row_key", "seq", "field", "val_type", "val_text", "val_int", "val_real"),
        "tbl",
        sorted({str(t) for t, _, _, _, _ in found}),
    )
    for tbl, rk, seq, field, vt, vt_s, vi, vr in field_rows:
        held_map.setdefault((str(tbl), str(rk), int(seq)), {})[str(field)] = _decode_val(str(vt), vt_s, vi, vr)
    return sorted(
        (Refused(str(tbl), held_map.get((str(tbl), str(rk), int(seq)), {}), int(uid), str(reason)) for tbl, rk, seq, uid, reason in found),
        key=lambda r: (r.table, row_pk_tuple(r.table, r.row), r.uid),
    )


def any_refused(conn: sqlite3.Connection) -> bool:
    return bool(ask_in_cached(conn, "refused_row", ("tbl",), "tbl", sorted(TABLE_ORDER)))


def refused_texts(conn: sqlite3.Connection, passages: Iterable[Row]) -> dict[str, str]:
    """`local_text.held_texts`, of the passages that are refused."""
    from gungye_wiki.adapters.store.local_text import has_columns

    wanted = {row["chunk_id"] for row in passages if row["text"] is None}
    if not wanted or not has_columns(conn, "refused_row", "tbl", "row_key", "seq", "uid", "reason"):
        return {}
    return {r.row["chunk_id"]: r.row["text"] for r in refused_in(conn, ["chunk"]) if r.row.get("chunk_id") in wanted and r.row.get("text") is not None}


def put_refused(db: Writing, refused: Iterable[Refused]) -> None:
    from gungye_wiki.adapters.store.file_tables import RefusedRow, RefusedRowField
    from gungye_wiki.adapters.store.rows import add

    header_rows: list[tuple[str, str, int, int, str]] = []
    field_rows: list[tuple[str, str, int, str, str, str | None, int | None, float | None]] = []
    counts: dict[tuple[str, str], int] = {}
    for r in refused:
        rk = KEY_SEP.join(str(p) for p in row_pk_tuple(r.table, r.row))
        key = (r.table, rk)
        seq = counts.get(key, 0)
        counts[key] = seq + 1
        header_rows.append((r.table, rk, seq, r.uid, r.reason))
        for field, val in sorted(r.row.items()):
            vt, vt_s, vi, vr = _encode_val(val)
            field_rows.append((r.table, rk, seq, str(field), vt, vt_s, vi, vr))
    add(db, RefusedRow, header_rows)
    add(db, RefusedRowField, field_rows)


def with_refused(table: str, rows: list[Row], refused: Iterable[Refused]) -> list[Row]:
    return sorted([*rows, *(r.row for r in refused)], key=lambda row: row_pk_tuple(table, row))


def parted(rows: Rows, pack: Pack, uids: Mapping[Any, int]) -> tuple[Rows, list[Refused]]:
    """The rows that keep every rule together, and all others."""
    from gungye_wiki.adapters.store.sqlite_store import refusal_of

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
