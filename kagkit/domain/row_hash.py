"""Bijective row keys and review row hashing."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from kagkit.domain.model import JSON_COLUMNS, TABLE_SPECS, canonical_json, row_pk_tuple

KEY_SEP = "|"
OMITTED_HASH_FIELDS: frozenset[str] = frozenset({"confidence", "origin"})
_VOLATILE_ANCHOR_KEYS: frozenset[str] = frozenset({"revision", "commit", "blob_sha"})
_VOLATILE_LOCATOR_KEYS: frozenset[str] = frozenset({"line", "line_end", "paragraph"})


def format_row_key(table: str, pk: tuple[Any, ...]) -> str:
    """Build canonical row_key `<table>:<pk1>[|<pk2>...]`."""
    if table not in TABLE_SPECS:
        raise ValueError(f"unknown table: {table}")
    parts: list[str] = []
    for item in pk:
        text = str(item)
        if KEY_SEP in text or "\n" in text or "\r" in text:
            raise ValueError(f"primary key value cannot contain {KEY_SEP!r} or newline: {text!r}")
        parts.append(text)
    return f"{table}:{KEY_SEP.join(parts)}"


def row_key_for_row(table: str, row: dict[str, Any]) -> str:
    return format_row_key(table, row_pk_tuple(table, row))


def parse_row_key(row_key: str) -> tuple[str, tuple[str, ...]]:
    """Parse canonical row_key back to `(table, pk_str_tuple)`."""
    if ":" not in row_key:
        raise ValueError(f"invalid row_key (missing ':'): {row_key!r}")
    table, rest = row_key.split(":", 1)
    if table not in TABLE_SPECS:
        raise ValueError(f"unknown table in row_key: {table!r}")
    _, pk_cols = TABLE_SPECS[table]
    parts = tuple(rest.split(KEY_SEP))
    if len(parts) != len(pk_cols):
        raise ValueError(
            f"row_key {row_key!r} expects {len(pk_cols)} key part(s), got {len(parts)}"
        )
    return table, parts


def compute_row_sha256(
    table: str,
    row: dict[str, Any],
    evidence_rows: list[dict[str, Any]],
) -> str:
    """SHA-256 of compact sorted JSON of row (minus confidence/origin) + evidence + '\\n'."""
    filtered_row: dict[str, Any] = {}
    for k, v in row.items():
        if k in OMITTED_HASH_FIELDS:
            continue
        if k in JSON_COLUMNS and v is not None:
            filtered_row[k] = json.loads(canonical_json(v))
        else:
            filtered_row[k] = v

    sorted_ev = sorted(evidence_rows, key=lambda r: int(r["seq"]))
    normalized_ev: list[dict[str, Any]] = []
    for ev in sorted_ev:
        loc_obj = json.loads(canonical_json(ev["locator_json"]))
        anc_obj = json.loads(canonical_json(ev["anchor_json"]))
        if isinstance(anc_obj, dict) and anc_obj.get("sha256"):
            anc_obj = {k: v for k, v in anc_obj.items() if k not in _VOLATILE_ANCHOR_KEYS}
            if isinstance(loc_obj, dict):
                loc_obj = {k: v for k, v in loc_obj.items() if k not in _VOLATILE_LOCATOR_KEYS}
        normalized_ev.append(
            {
                "row_key": ev["row_key"],
                "seq": int(ev["seq"]),
                "kind": ev["kind"],
                "source": ev["source"],
                "locator_json": loc_obj,
                "anchor_json": anc_obj,
            }
        )

    payload = {"table": table, "row": filtered_row, "evidence": normalized_ev}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
