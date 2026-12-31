"""Fixed `sqldump-6` subtype table naming helpers (pure domain, zero I/O, zero regular expressions)."""

from __future__ import annotations

import hashlib

# Fixed reserved subtype suffixes for format sqldump-6. Never add to these after 0.9.0,
# or existing pack type names would hash to a different SQL file name across versions.
RESERVED_NODE_SLUGS: frozenset[str] = frozenset({
    "attr", "attr_by_val", "attr_extra", "by_label", "by_type",
    "concept", "concept_by_concept", "concept_row",
    "concept_row_item", "concept_row_item_gone", "concept_row_number_stays",
    "fts", "fts_config", "fts_content", "fts_data", "fts_docsize", "fts_idx",
    "fts_key", "fts_key_by_id",
    "function_param", "function_signature",
    "gap_candidate",
    "item", "item_gone", "name", "number_stays", "review", "source",
    "source_index_entry", "table_key", "table_key_column",
})
RESERVED_EDGE_SLUGS: frozenset[str] = frozenset({
    "attr_extra", "by_dst", "row", "row_item", "row_item_gone", "row_number_stays",
})


def is_safe_ident(value: str) -> bool:
    """True when `value` matches `[a-z][a-z0-9_]*` using pure string checks."""
    return (
        bool(value)
        and "a" <= value[0] <= "z"
        and all("a" <= ch <= "z" or "0" <= ch <= "9" or ch == "_" for ch in value)
    )


def quote_ident(name: str) -> str:
    """Quotes a SQLite identifier safely (`"` -> `""`), refusing NUL bytes."""
    if "\x00" in name:
        raise ValueError(f"identifier contains NUL byte: {name!r}")
    return '"' + name.replace('"', '""') + '"'


def subtype_slug(prefix: str, key: str) -> str:
    """Maps any pack node/edge type key to a collision-safe lowercase SQLite/file identifier.

    Safe lowercase ASCII identifiers (not starting with `t_`, not ending with `_row`, not in
    the fixed `sqldump-6` reserved sets, and `<= 64` chars with `_row`) keep `f"{prefix}_{key}"`;
    every other key uses a 12-hex SHA-256 digest (`f"{prefix}_t_<12hex>"`).
    """
    reserved = RESERVED_NODE_SLUGS if prefix == "node" else RESERVED_EDGE_SLUGS
    if (
        is_safe_ident(key)
        and not key.startswith("t_")
        and not key.endswith("_row")
        and key not in reserved
        and len(f"{prefix}_{key}_row") <= 64
    ):
        return f"{prefix}_{key}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}_t_{digest}"
