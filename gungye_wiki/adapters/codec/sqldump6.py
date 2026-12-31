"""Normalized `sqldump-6` dump codec: zero `*_json` columns in `dumps/*.sql`.

Core tables keep only scalar columns and `uid`. Typed metadata lives in:
- `node_<type>.sql` (1:1 subtype rows for node attributes)
- `edge_<rel>.sql` (1:1 subtype rows for edge attributes)
- `source_setting.sql` (normalized tree for source settings)
- `evidence_locator.sql`, `evidence_locator_extra.sql`, `evidence_anchor.sql`, `evidence_anchor_extra.sql`
- `chunk_locator.sql`, `chunk_locator_extra.sql`, `chunk_anchor.sql`, `chunk_anchor_extra.sql`
- `deleted_row_move.sql`, `deleted_row_item.sql`, `deleted_row_field.sql`, `deleted_row_filled.sql`, `deleted_row_migration.sql`
"""

from __future__ import annotations

import functools
import json
import math
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.codec import deletions as deleted
from gungye_wiki.adapters.codec.sqldump6_accel import dump_lines, plain_values
from gungye_wiki.domain import table_parts, tsid
from gungye_wiki.domain.disclosure import needs_newer
from gungye_wiki.domain.joined_lines import OUT_OF_ORDER, LineOrder, each_once, say_differently
from gungye_wiki.domain.model import (
    SIDE_SPECS,
    TABLE_ORDER,
    TABLE_SPECS,
    DumpFormatError,
    Rows,
    canonical_json,
    row_pk_tuple,
)
from gungye_wiki.domain.removal import DELETED, Content, Deletions, _Owners
from gungye_wiki.domain.row_hash import parse_row_key, row_key_for_row
from gungye_wiki.domain.row_time import line_problem as side_problem
from gungye_wiki.domain.row_uids import COLUMN as UID, drop_old_places, one_row_each, settle_lines
from gungye_wiki.domain.signs import is_hex
from gungye_wiki.domain.sqldump6_child_attrs import (
    CHILD_ATTR_FIELDS,
    SOURCE_INDEX_LISTS,
    ParamRow,
    SigRow,
    TableKeyColRow,
    TableKeyRow,
    decode_gap_candidates,
    decode_signature,
    decode_source_index_list,
    decode_table_indexes,
    encode_gap_candidates,
    encode_signature,
    encode_source_index_list,
    encode_table_indexes,
)
from gungye_wiki.domain.sqldump6_names import (
    RESERVED_EDGE_SLUGS as RESERVED_EDGE_SLUGS,
    RESERVED_NODE_SLUGS as RESERVED_NODE_SLUGS,
    is_safe_ident,
    quote_ident as quote_ident,
    subtype_slug as subtype_slug,
)
from gungye_wiki.domain.stale_note import note_problem
from gungye_wiki.domain.table_files import NO_LINE, by_table, digits_of, fault, path_of, table_of
from gungye_wiki.domain.table_parts import file_of_row, in_order
from gungye_wiki.domain.text_hash import sha256_text

FORMAT = "sqldump-6"


def _scan_sql_string(expr: str, start: int) -> tuple[str, int]:
    """Reads one single-quoted SQL string starting at `start` (`''` -> `'`)."""
    if not expr.startswith("'", start):
        raise ValueError("unterminated SQL string literal")
    at = start + 1
    while (end := expr.find("'", at)) >= 0:
        if not expr.startswith("'", end + 1):
            return expr[start + 1:end].replace("''", "'"), end + 1
        at = end + 2
    raise ValueError("unterminated SQL string literal")


def _is_int_lit(tok: str) -> bool:
    body = tok[1:] if tok.startswith("-") else tok
    return bool(body) and body.isascii() and body.isdigit()


def _is_float_lit(tok: str) -> bool:
    if not tok or not any(ch in tok for ch in ".eE"):
        return False
    body = tok[1:] if tok.startswith("-") else tok
    if not body or not body[0].isascii() or not body[0].isdigit():
        return False
    if not all(ch.isdigit() or ch in ".eE+-" for ch in body):
        return False
    try:
        return math.isfinite(float(tok))
    except ValueError:
        return False

_CORE_JSON_DROPPED: dict[str, tuple[str, ...]] = {
    "source": ("settings_json",),
    "node": ("attrs_json",),
    "edge": ("attrs_json",),
    "evidence": ("locator_json", "anchor_json"),
    "chunk": ("locator_json", "anchor_json", "text"),
    "deleted_row": ("moves", "content"),
}

LOCATOR_COLS: tuple[tuple[str, str], ...] = (
    ("path", "text"), ("line", "int"), ("line_end", "int"), ("symbol", "text"),
    ("doc_id", "text"), ("section", "text"), ("paragraph", "int"),
    ("file", "text"), ("unit_id", "text"), ("unit_kind", "text"), ("connector", "text"),
    ("origin_url", "text"), ("page_id", "text"), ("file_key", "text"), ("node_id", "text"),
    ("ticket_key", "text"), ("ticket_status", "text"),
    ("act", "text"), ("article", "text"), ("clause", "int"), ("item", "text"),
    ("said", "text"), ("not_named_at", "text"), ("from", "text"),
)
ANCHOR_COLS: tuple[tuple[str, str], ...] = (
    ("sha256", "text"), ("commit", "text"), ("revision", "text"), ("version", "text"),
    ("effective_from", "text"), ("retrieved_at", "text"),
    ("file", "text"), ("snapshot", "text"), ("snippet", "text"), ("items_read", "text"),
)
_LOC_NAMES: tuple[str, ...] = tuple(n for n, _ in LOCATOR_COLS)
_ANC_NAMES: tuple[str, ...] = tuple(n for n, _ in ANCHOR_COLS)

DETAIL_TABLES: tuple[str, ...] = (
    "source_setting",
    "node_attr_extra",
    "node_function_signature",
    "node_function_param",
    "node_gap_candidate",
    "node_table_key",
    "node_table_key_column",
    "node_source_index_entry",
    "edge_attr_extra",
    "evidence_locator",
    "evidence_locator_extra",
    "evidence_anchor",
    "evidence_anchor_extra",
    "chunk_locator",
    "chunk_locator_extra",
    "chunk_anchor",
    "chunk_anchor_extra",
    "deleted_row_move",
    "deleted_row_item",
    "deleted_row_field",
    "deleted_row_filled",
    "deleted_row_migration",
)
_NON_SUBTYPE_NODE = frozenset({
    "node_concept", "node_attr", "node_source", "node_review", "node_name", "node_fts", "node_fts_key",
})
_FIXED_KNOWN = frozenset((*TABLE_ORDER, *SIDE_SPECS, *DETAIL_TABLES))
_UNION_SIDE = frozenset({
    "row_time", "note", "deleted_row",
    "deleted_row_move", "deleted_row_item", "deleted_row_field", "deleted_row_filled", "deleted_row_migration",
})


def is_node_subtype(table: str) -> bool:
    return (
        table.startswith("node_")
        and table not in _NON_SUBTYPE_NODE
        and table not in DETAIL_TABLES
        and is_safe_ident(table)
        and len(table) <= 60
    )


def is_edge_subtype(table: str) -> bool:
    return (
        table.startswith("edge_")
        and table not in DETAIL_TABLES
        and is_safe_ident(table)
        and len(table) <= 60
    )


def is_sqldump6_table(table: str) -> bool:
    return table in _FIXED_KNOWN or is_node_subtype(table) or is_edge_subtype(table)


def is_union_table(table: str) -> bool:
    return table in _UNION_SIDE


DETAIL_SHA = "detail_sha"
DETAIL_SHA_TABLES: frozenset[str] = frozenset({"source", "node", "edge", "evidence", "chunk", "deleted_row"})
_DEL_TABLES: tuple[str, ...] = (
    "deleted_row",
    "deleted_row_move",
    "deleted_row_item",
    "deleted_row_field",
    "deleted_row_filled",
    "deleted_row_migration",
)


def _deleted_detail_payload(row: Mapping[str, Any]) -> dict[str, Any] | None:
    """Canonical logical payload of a `deleted_row`'s details (`None` when all are empty)."""
    raw_moves = row.get("moves")
    moves = [str(mv) for mv in json.loads(str(raw_moves or "[]"))]
    content = Content.read(row.get("content"))
    items: list[dict[str, Any]] = []
    seen_meta: set[str] = set()
    for tbl, r in sorted(
        ((t, dict(item)) for t, group in content.rows.items() for item in group),
        key=lambda x: (x[0], _deleted_item_key(x[0], x[1])),
    ):
        ikey = _deleted_item_key(tbl, r)
        seen_meta.add(ikey)
        if tbl in ("evidence", "review"):
            cnt_key = str(r["seq" if tbl == "evidence" else "round"])
            item_uid = content.uids.get(str(r["row_key"]), {}).get(tbl, {}).get(cnt_key)
        else:
            item_uid = content.uids.get(ikey, {}).get("row")
        fields: dict[str, Any] = {}
        for fname, fval in sorted(r.items()):
            if fname in _DEL_JSON_PREFIX:
                prefix = _DEL_JSON_PREFIX[fname]
                for sub_k, sub_v in sorted(_parse_obj(fval).items()):
                    fields[f"{prefix}{sub_k}"] = sub_v
            else:
                fields[str(fname)] = fval
        entry: dict[str, Any] = {"tbl": tbl, "item_key": ikey, "item_uid": item_uid, "fields": fields}
        if ikey in content.times:
            entry["times"] = list(content.times[ikey])
        if ikey in content.who:
            entry["who"] = list(content.who[ikey])
        items.append(entry)
    for meta_key in sorted((set(content.times) | set(content.who)) - seen_meta):
        entry = {"tbl": "__meta__", "item_key": meta_key, "item_uid": None, "fields": {}}
        if meta_key in content.times:
            entry["times"] = list(content.times[meta_key])
        if meta_key in content.who:
            entry["who"] = list(content.who[meta_key])
        items.append(entry)
    filled = {str(k): str(v) for k, v in sorted(content.filled.items())}
    migrations = [str(m) for m in content.applied]
    if not (moves or items or filled or migrations):
        return None
    return {"filled": filled, "items": items, "migrations": migrations, "moves": moves}


def detail_digest(table: str, row: Mapping[str, Any]) -> str | None:
    """Short canonical digest over a row's logical details (`None` when the row has no details)."""
    if table == "source":
        payload: Any = _parse_obj(row.get("settings_json"))
        if not payload:
            return None
    elif table in ("node", "edge"):
        payload = _parse_obj(row.get("attrs_json"))
        if not payload:
            return None
    elif table in ("evidence", "chunk"):
        loc = _parse_obj(row.get("locator_json"))
        gye = _parse_obj(row.get("anchor_json"))
        if not loc and not gye:
            return None
        payload = {"anchor": gye, "locator": loc}
    elif table == "deleted_row":
        payload = _deleted_detail_payload(row)
        if payload is None:
            return None
    else:
        return None
    return sha256_text(canonical_json(payload))[:16]


def core_columns(table: str) -> tuple[str, ...]:
    """Columns emitted on `dumps/<table>.sql` in `sqldump-6` (zero `*_json`)."""
    dropped = _CORE_JSON_DROPPED.get(table, ())
    base = SIDE_SPECS[table][0] if table in SIDE_SPECS else TABLE_SPECS[table][0]
    cols = tuple(c for c in base if c not in dropped)
    if table in DETAIL_SHA_TABLES:
        return (*cols, DETAIL_SHA, UID)
    return cols if table == "row_time" else (*cols, UID)


_CORE_JSON_MARKER: tuple[tuple[str, str], ...] = (
    ("source", '"settings_json"'),
    ("node", '"attrs_json"'),
    ("evidence", '"locator_json"'),
    ("chunk", '"locator_json"'),
)


def has_sqldump6_files(files: Mapping[str, bytes]) -> bool:
    """True when `files` looks like a `sqldump-6` dump set."""
    for name in files:
        tbl = table_of(name)
        if tbl in DETAIL_TABLES or is_node_subtype(tbl) or is_edge_subtype(tbl):
            return True
    markers = dict(_CORE_JSON_MARKER)
    for name, data in files.items():
        tbl = table_of(name)
        if tbl in markers and data:
            first = data.split(b"\n", 1)[0].decode("utf-8", errors="ignore")
            if first.startswith(f'INSERT INTO "{tbl}" ') and markers[tbl] not in first:
                return True
    return False


def encode_literal(val: Any) -> str:
    """Encodes a typed scalar as a deterministic single-line SQL literal."""
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        text = repr(val)
        if "." not in text and "e" not in text and "E" not in text:
            text += ".0"
        return text
    text = str(val)
    if "\n" not in text and "\r" not in text:
        return "'" + text.replace("'", "''") + "'"
    parts: list[str] = []
    buf: list[str] = []
    for ch in text:
        if ch == "\n":
            if buf:
                parts.append("'" + "".join(buf).replace("'", "''") + "'")
                buf = []
            parts.append("char(10)")
        elif ch == "\r":
            if buf:
                parts.append("'" + "".join(buf).replace("'", "''") + "'")
                buf = []
            parts.append("char(13)")
        else:
            buf.append(ch)
    if buf or not parts:
        parts.append("'" + "".join(buf).replace("'", "''") + "'")
    return " || ".join(parts)


def _parse_concat(expr: str, i: int, n: int, first: str | None) -> tuple[str, int]:
    """Parses `||`-concatenated SQL string pieces and `char(10)`/`char(13)`."""
    chunks: list[str] = [first] if first is not None else []
    if first is not None:
        while i < n and (expr[i] == " " or expr[i] == "\t"):
            i += 1
        if not expr.startswith("||", i):
            return first, i
        i += 2
    while True:
        while i < n and (expr[i] == " " or expr[i] == "\t"):
            i += 1
        if i < n and expr[i] == "'":
            piece, i = _scan_sql_string(expr, i)
            chunks.append(piece)
        elif expr.startswith("char(10)", i):
            chunks.append("\n")
            i += 8
        elif expr.startswith("char(13)", i):
            chunks.append("\r")
            i += 8
        else:
            raise ValueError(f"unexpected token in string concatenation at {i}")
        while i < n and (expr[i] == " " or expr[i] == "\t"):
            i += 1
        if expr.startswith("||", i):
            i += 2
            continue
        break
    return "".join(chunks), i


def parse_values(expr: str) -> list[Any]:
    """Parses a single-line SQL VALUES list supporting NULL, TRUE/FALSE, int, float, strings, char(10)/char(13), ||."""
    if (native := plain_values(expr)) is not None:
        return native
    values: list[Any] = []
    n = len(expr)
    i = 0
    while i < n:
        while i < n and (expr[i] == " " or expr[i] == "\t"):
            i += 1
        if i >= n:
            break
        ch = expr[i]
        if ch == "'":
            piece, i = _scan_sql_string(expr, i)
            while i < n and (expr[i] == " " or expr[i] == "\t"):
                i += 1
            if i >= n or expr[i] == ",":
                values.append(piece)
            else:
                text, i = _parse_concat(expr, i, n, piece)
                values.append(text)
        elif ch == "N" and expr.startswith("NULL", i) and (i + 4 == n or expr[i + 4] in ", \t"):
            values.append(None)
            i += 4
        elif ch == "T" and expr.startswith("TRUE", i) and (i + 4 == n or expr[i + 4] in ", \t"):
            values.append(True)
            i += 4
        elif ch == "F" and expr.startswith("FALSE", i) and (i + 5 == n or expr[i + 5] in ", \t"):
            values.append(False)
            i += 5
        elif ch == "c" and expr.startswith("char(", i):
            text, i = _parse_concat(expr, i, n, None)
            values.append(text)
        else:
            comma = expr.find(",", i)
            end = n if comma == -1 else comma
            raw = expr[i:end].rstrip(" \t")
            if raw and " " not in raw and "\t" not in raw:
                if _is_int_lit(raw):
                    values.append(int(raw))
                elif _is_float_lit(raw):
                    values.append(float(raw))
                else:
                    raise ValueError(f"unexpected SQL literal at {i}")
                i = end
            else:
                start = i
                while i < n and expr[i] not in ", \t":
                    i += 1
                tok = expr[start:i]
                if _is_int_lit(tok):
                    values.append(int(tok))
                elif _is_float_lit(tok):
                    values.append(float(tok))
                else:
                    raise ValueError(f"unexpected SQL literal at {start}")
        while i < n and (expr[i] == " " or expr[i] == "\t"):
            i += 1
        if i < n:
            if expr[i] == ",":
                i += 1
            else:
                raise ValueError(f"expected ',' at {i}")
    return values


def _parse_quoted_ident(text: str, pos: int) -> tuple[str, int]:
    """Parses one double-quoted SQLite identifier starting at `pos` (`""` -> `"`)."""
    if not text.startswith('"', pos):
        raise ValueError(NO_LINE)
    end = text.find('"', pos + 1)
    if end == -1:
        raise ValueError(NO_LINE)
    if not text.startswith('"', end + 1):
        return text[pos + 1 : end], end + 1
    n = len(text)
    i = end
    chars: list[str] = [text[pos + 1 : end]]
    while i < n:
        ch = text[i]
        if ch == '"':
            if i + 1 < n and text[i + 1] == '"':
                chars.append('"')
                i += 2
                continue
            return "".join(chars), i + 1
        chars.append(ch)
        i += 1
    raise ValueError(NO_LINE)


def format_insert(table: str, columns: Sequence[str], row: Mapping[str, Any]) -> str:
    cols_sql = ", ".join(quote_ident(c) for c in columns)
    vals_sql = ", ".join(encode_literal(row.get(c)) for c in columns)
    return f"INSERT INTO {quote_ident(table)} ({cols_sql}) VALUES ({vals_sql});"


@functools.lru_cache(maxsize=512)
def _parse_insert_header(header: str, expected_table: str) -> tuple[str, ...] | None:
    prefix = "INSERT INTO "
    if not header.startswith(prefix):
        return None
    try:
        table, pos = _parse_quoted_ident(header, len(prefix))
    except ValueError:
        return None
    if table != expected_table or not header.startswith(" (", pos):
        return None
    pos += 2
    cols: list[str] = []
    n = len(header)
    while True:
        try:
            col, pos = _parse_quoted_ident(header, pos)
        except ValueError:
            return None
        cols.append(col)
        if header.startswith(", ", pos):
            pos += 2
            continue
        if pos == n:
            return tuple(cols)
        return None


def parse_insert(line: str, expected_table: str) -> dict[str, Any]:
    prefix = "INSERT INTO "
    if not line.startswith(prefix) or not line.endswith(");"):
        raise ValueError(NO_LINE)
    sep = line.find(") VALUES (")
    cached_cols = _parse_insert_header(line[:sep], expected_table) if sep != -1 else None
    if cached_cols is not None:
        vals = parse_values(line[sep + 10 : -2])
        if len(cached_cols) != len(vals):
            raise ValueError(f"column/value count mismatch in {expected_table}: {len(cached_cols)} vs {len(vals)}")
        return dict(zip(cached_cols, vals, strict=True))
    table, pos = _parse_quoted_ident(line, len(prefix))
    if table != expected_table:
        raise ValueError(f"the row is not one of table {expected_table!r}")
    if not line.startswith(" (", pos):
        raise ValueError(NO_LINE)
    pos += 2
    cols: list[str] = []
    while True:
        col, pos = _parse_quoted_ident(line, pos)
        cols.append(col)
        if line.startswith(", ", pos):
            pos += 2
            continue
        if line.startswith(") VALUES (", pos):
            pos += len(") VALUES (")
            break
        raise ValueError(NO_LINE)
    vals_raw = line[pos:-2]
    vals = parse_values(vals_raw)
    if len(cols) != len(vals):
        raise ValueError(f"column/value count mismatch in {table}: {len(cols)} vs {len(vals)}")
    return dict(zip(cols, vals, strict=True))


def _encode_scalar(val: Any) -> tuple[str, str | None, int | None, float | None]:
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
    return "text", canonical_json(val), None, None


def _decode_scalar(val_type: str, val_text: str | None, val_int: int | None, val_real: float | None) -> Any:
    if val_type == "null":
        return None
    if val_type == "bool":
        if val_int not in (0, 1) or isinstance(val_int, bool):
            raise ValueError("invalid bool")
        return bool(val_int)
    if val_type == "int":
        if val_int is None or isinstance(val_int, bool):
            raise ValueError("invalid int")
        return val_int
    if val_type == "float":
        if val_real is None:
            raise ValueError("invalid float")
        return val_real
    if val_type == "str":
        return val_text if val_text is not None else ""
    if val_type == "text":
        if val_text is None:
            raise ValueError("invalid text")
        return json.loads(val_text)
    raise ValueError("invalid val_type")


def _parse_obj(raw: Any) -> dict[str, Any]:
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return raw
    obj = json.loads(str(raw))
    return obj if isinstance(obj, dict) else {}


def _encode_tree(owner_uid: str, data: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    counter = 0

    def walk(node: Any, parent_id: int | None, key_name: str | None, seq: int | None) -> None:
        nonlocal counter
        counter += 1
        eid = counter
        if isinstance(node, dict):
            out.append({"source_uid": owner_uid, "entry_id": eid, "parent_id": parent_id, "key_name": key_name, "seq": seq, "val_type": "dict", "val_text": None, "val_int": None, "val_real": None})
            for k, v in sorted(node.items()):
                walk(v, eid, str(k), None)
        elif isinstance(node, list):
            out.append({"source_uid": owner_uid, "entry_id": eid, "parent_id": parent_id, "key_name": key_name, "seq": seq, "val_type": "list", "val_text": None, "val_int": None, "val_real": None})
            for idx, v in enumerate(node):
                walk(v, eid, None, idx)
        else:
            vt, vt_s, vi, vr = _encode_scalar(node)
            if vt == "text":
                vt = "str"
            out.append({"source_uid": owner_uid, "entry_id": eid, "parent_id": parent_id, "key_name": key_name, "seq": seq, "val_type": vt, "val_text": vt_s, "val_int": vi, "val_real": vr})

    for k, v in sorted(data.items()):
        walk(v, None, str(k), None)
    return out


def _decode_tree(entries: Sequence[dict[str, Any]]) -> dict[str, Any]:
    if not entries:
        return {}
    values: dict[int, Any] = {}
    meta: dict[int, tuple[int | None, str | None, str]] = {}
    for row in sorted(entries, key=lambda r: int(r["entry_id"])):
        ei = int(row["entry_id"])
        vt = str(row["val_type"])
        meta[ei] = (None if row["parent_id"] is None else int(row["parent_id"]), row["key_name"], vt)
        if vt == "dict":
            values[ei] = {}
        elif vt == "list":
            values[ei] = []
        else:
            values[ei] = _decode_scalar(vt, row["val_text"], row["val_int"], row["val_real"])
    root: dict[str, Any] = {}
    for ei in sorted(meta):
        parent_id, key_name, _ = meta[ei]
        if parent_id is None:
            if key_name is not None:
                root[str(key_name)] = values[ei]
        else:
            parent = values[parent_id]
            if isinstance(parent, dict) and key_name is not None:
                parent[str(key_name)] = values[ei]
            elif isinstance(parent, list):
                parent.append(values[ei])
    return root


def _split_fixed(
    key_vals: dict[str, Any],
    data: dict[str, Any],
    spec_cols: tuple[tuple[str, str], ...],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    fixed: dict[str, Any] = dict(key_vals)
    used: set[str] = set()
    extras: list[dict[str, Any]] = []
    for cname, ctype in spec_cols:
        if cname not in data:
            fixed[cname] = None
            continue
        val = data[cname]
        if val is None:
            fixed[cname] = None
            extras.append({**key_vals, "field": cname, "val_type": "null", "val_text": None, "val_int": None, "val_real": None})
            used.add(cname)
        elif ctype == "int" and not isinstance(val, bool) and isinstance(val, int):
            fixed[cname] = val
            used.add(cname)
        elif ctype == "text" and isinstance(val, str):
            fixed[cname] = val
            used.add(cname)
        else:
            fixed[cname] = None
            vt, vt_s, vi, vr = _encode_scalar(val)
            extras.append({**key_vals, "field": cname, "val_type": vt, "val_text": vt_s, "val_int": vi, "val_real": vr})
            used.add(cname)
    for cname, val in sorted(data.items()):
        if cname not in used:
            vt, vt_s, vi, vr = _encode_scalar(val)
            extras.append({**key_vals, "field": str(cname), "val_type": vt, "val_text": vt_s, "val_int": vi, "val_real": vr})
    return fixed, sorted(extras, key=lambda extra: str(extra["field"]))


def _deleted_item_key(table: str, row: Mapping[str, Any]) -> str:
    if table in ("evidence", "review"):
        cnt = row["seq" if table == "evidence" else "round"]
        return f"{row['row_key']}#{cnt}"
    return row_key_for_row(table, dict(row))


def _file_bytes(table: str, columns: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> bytes:
    if not rows:
        return b""
    return "".join(f"{format_insert(table, columns, row)}\n" for row in rows).encode("utf-8")


_FIXED_SCHEMAS: dict[str, tuple[str, ...]] = {
    "source_setting": ("source_uid", "entry_id", "parent_id", "key_name", "seq", "val_type", "val_text", "val_int", "val_real"),
    "node_attr_extra": ("node_uid", "field", "val_type", "val_text", "val_int", "val_real"),
    "node_function_signature": ("node_uid", "n", "returns"),
    "node_function_param": ("node_uid", "n", "seq", "name", "type", "optional", "keywords", "variadic"),
    "node_gap_candidate": ("node_uid", "seq", "candidate"),
    "node_table_key": ("node_uid", "seq", "kind", "name"),
    "node_table_key_column": ("node_uid", "key_seq", "seq", "column"),
    "node_source_index_entry": ("node_uid", "list", "seq", "name", "value"),
    "edge_attr_extra": ("edge_uid", "field", "val_type", "val_text", "val_int", "val_real"),
    "evidence_locator": ("evidence_uid", *_LOC_NAMES),
    "evidence_locator_extra": ("evidence_uid", "field", "val_type", "val_text", "val_int", "val_real"),
    "evidence_anchor": ("evidence_uid", *_ANC_NAMES),
    "evidence_anchor_extra": ("evidence_uid", "field", "val_type", "val_text", "val_int", "val_real"),
    "chunk_locator": ("chunk_uid", *_LOC_NAMES),
    "chunk_locator_extra": ("chunk_uid", "field", "val_type", "val_text", "val_int", "val_real"),
    "chunk_anchor": ("chunk_uid", *_ANC_NAMES),
    "chunk_anchor_extra": ("chunk_uid", "field", "val_type", "val_text", "val_int", "val_real"),
    "deleted_row_move": ("deleted_row_uid", "seq", "move_name"),
    "deleted_row_item": ("deleted_row_uid", "tbl", "item_key", "item_uid", "created_at", "updated_at", "written_by", "reviewed_by"),
    "deleted_row_field": ("deleted_row_uid", "tbl", "item_key", "field", "val_type", "val_text", "val_int", "val_real"),
    "deleted_row_filled": ("deleted_row_uid", "gap_key", "filled_by"),
    "deleted_row_migration": ("deleted_row_uid", "seq", "migration"),
}


def as_written(line: str, table: str) -> str:
    """The line as it is written for the row it says: a table whose lines are not made from the database. ValueError: it says none."""
    return format_insert(table, _FIXED_SCHEMAS.get(table) or core_columns(table), parse_insert(line, table))


def _uid_text(val: int | str) -> str:
    return val if isinstance(val, str) else tsid.to_text(val)


def _split_attrs(
    fk_col: str,
    uid: str,
    attrs: dict[str, Any],
    extras: list[dict[str, Any]],
) -> dict[str, Any]:
    direct: dict[str, Any] = {}
    used_low: set[str] = {fk_col}
    for fk, fv in sorted(attrs.items()):
        if fv is None or isinstance(fv, (dict, list)) or fk.lower() in used_low or "\x00" in fk:
            vt, vt_s, vi, vr = _encode_scalar(fv)
            extras.append({fk_col: uid, "field": fk, "val_type": vt, "val_text": vt_s, "val_int": vi, "val_real": vr})
        else:
            used_low.add(fk.lower())
            direct[fk] = fv
    return direct


def _encode_core_and_children(
    rows_by_table: Mapping[str, Sequence[Mapping[str, Any]]],
    uids_by_table: Mapping[str, Sequence[int | str]],
    files: dict[str, bytes],
    detail_rows: dict[str, list[dict[str, Any]]],
) -> tuple[dict[str, list[tuple[str, dict[str, Any]]]], dict[str, list[tuple[str, dict[str, Any]]]]]:
    node_subs: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    edge_subs: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for table in TABLE_ORDER:
        items = list(rows_by_table.get(table, ()))
        uids = list(uids_by_table.get(table, ()))
        if not items:
            if table != "former_name":
                files[table] = b""
            continue
        paired = sorted(
            ((dict(r), _uid_text(u)) for r, u in zip(items, uids, strict=True)),
            key=lambda x: row_pk_tuple(table, x[0]),
        )
        out_core = (
            [{**r, DETAIL_SHA: detail_digest(table, r), UID: u} for r, u in paired]
            if table in DETAIL_SHA_TABLES
            else [{**r, UID: u} for r, u in paired]
        )
        files[table] = _file_bytes(table, core_columns(table), out_core)
        if table == "source":
            for r, u in paired:
                detail_rows["source_setting"].extend(_encode_tree(u, _parse_obj(r.get("settings_json"))))
        elif table == "node":
            for r, u in paired:
                if attrs := _parse_obj(r.get("attrs_json")):
                    tkey = str(r["type"])
                    if tkey == "function" and attrs.get("signature") is not None:
                        sigs, params = encode_signature(attrs["signature"])
                        detail_rows["node_function_signature"].extend(
                            {"node_uid": u, "n": n, "returns": ret} for n, ret in sigs
                        )
                        detail_rows["node_function_param"].extend(
                            {"node_uid": u, "n": n, "seq": seq, "name": name, "type": kind, "optional": opt, "keywords": kw, "variadic": var}
                            for n, seq, name, kind, opt, kw, var in params
                        )
                        attrs = {k: v for k, v in attrs.items() if k not in CHILD_ATTR_FIELDS["function"]}
                    elif tkey == "gap" and attrs.get("candidates") is not None:
                        detail_rows["node_gap_candidate"].extend(
                            {"node_uid": u, "seq": seq, "candidate": cand}
                            for seq, cand in encode_gap_candidates(attrs["candidates"])
                        )
                        attrs = {k: v for k, v in attrs.items() if k not in CHILD_ATTR_FIELDS["gap"]}
                    elif tkey == "table" and attrs.get("indexes") is not None:
                        tkeys, tcols = encode_table_indexes(attrs["indexes"])
                        detail_rows["node_table_key"].extend(
                            {"node_uid": u, "seq": seq, "kind": kind, "name": name} for seq, kind, name in tkeys
                        )
                        detail_rows["node_table_key_column"].extend(
                            {"node_uid": u, "key_seq": kseq, "seq": seq, "column": col} for kseq, seq, col in tcols
                        )
                        attrs = {k: v for k, v in attrs.items() if k not in CHILD_ATTR_FIELDS["table"]}
                    elif tkey == "source_index":
                        emitted_lists: set[str] = set()
                        for lname in SOURCE_INDEX_LISTS:
                            if attrs.get(lname) is not None:
                                emitted_lists.add(lname)
                                detail_rows["node_source_index_entry"].extend(
                                    {"node_uid": u, "list": lst, "seq": seq, "name": name, "value": val}
                                    for lst, seq, name, val in encode_source_index_list(lname, attrs[lname])
                                )
                        if emitted_lists:
                            attrs = {k: v for k, v in attrs.items() if k not in emitted_lists}
                    if attrs and (direct := _split_attrs("node_uid", u, attrs, detail_rows["node_attr_extra"])):
                        node_subs.setdefault(tkey, []).append((u, direct))
        elif table == "edge":
            for r, u in paired:
                if attrs := _parse_obj(r.get("attrs_json")):
                    if direct_e := _split_attrs("edge_uid", u, attrs, detail_rows["edge_attr_extra"]):
                        edge_subs.setdefault(str(r["rel"]), []).append((u, direct_e))
        elif table in ("evidence", "chunk"):
            fk = f"{table}_uid"
            for r, u in paired:
                kv = {fk: u}
                lf, le = _split_fixed(kv, _parse_obj(r.get("locator_json")), LOCATOR_COLS)
                af, ae = _split_fixed(kv, _parse_obj(r.get("anchor_json")), ANCHOR_COLS)
                detail_rows[f"{table}_locator"].append(lf)
                detail_rows[f"{table}_locator_extra"].extend(le)
                detail_rows[f"{table}_anchor"].append(af)
                detail_rows[f"{table}_anchor_extra"].extend(ae)
    return node_subs, edge_subs


def _encode_subtypes(
    prefix: str,
    fk_col: str,
    subs: Mapping[str, list[tuple[str, dict[str, Any]]]],
    files: dict[str, bytes],
) -> None:
    seen: dict[str, str] = {}
    for key in sorted(subs):
        sub_name = subtype_slug(prefix, key)
        if sub_name in seen:
            raise ValueError(f"{prefix} subtype dump collision: {seen[sub_name]!r} and {key!r} -> {sub_name!r}")
        seen[sub_name] = key
        entries = subs[key]
        fields = sorted({f for _, attrs in entries for f in attrs})
        cols = (fk_col, *fields)
        sub_out = [{fk_col: uid, **{f: attrs.get(f) for f in fields}} for uid, attrs in entries]
        files[sub_name] = _file_bytes(sub_name, cols, sub_out)


_DEL_JSON_PREFIX: dict[str, str] = {
    "attrs_json": "attr:",
    "locator_json": "locator:",
    "anchor_json": "anchor:",
    "settings_json": "setting:",
}
_DEL_PREFIX_TO_COL: tuple[tuple[str, str], ...] = tuple((p, c) for c, p in _DEL_JSON_PREFIX.items())


def _detail_parent_and_key(table: str, row: Mapping[str, Any]) -> tuple[str, str, tuple[Any, ...]] | None:
    if is_node_subtype(table):
        return "node", str(row["node_uid"]), ()
    if is_edge_subtype(table):
        return "edge", str(row["edge_uid"]), ()
    if table == "source_setting":
        return "source", str(row["source_uid"]), (int(row["entry_id"]),)
    if table == "node_attr_extra":
        return "node", str(row["node_uid"]), (str(row["field"]),)
    if table == "node_function_signature":
        return "node", str(row["node_uid"]), (int(row["n"]),)
    if table == "node_function_param":
        return "node", str(row["node_uid"]), (int(row["n"]), int(row["seq"]))
    if table == "node_gap_candidate":
        return "node", str(row["node_uid"]), (int(row["seq"]),)
    if table == "node_table_key":
        return "node", str(row["node_uid"]), (int(row["seq"]),)
    if table == "node_table_key_column":
        return "node", str(row["node_uid"]), (int(row["key_seq"]), int(row["seq"]))
    if table == "node_source_index_entry":
        return "node", str(row["node_uid"]), (str(row["list"]), int(row["seq"]))
    if table == "edge_attr_extra":
        return "edge", str(row["edge_uid"]), (str(row["field"]),)
    if table in ("evidence_locator", "evidence_anchor"):
        return "evidence", str(row["evidence_uid"]), ()
    if table in ("evidence_locator_extra", "evidence_anchor_extra"):
        return "evidence", str(row["evidence_uid"]), (str(row["field"]),)
    if table in ("chunk_locator", "chunk_anchor"):
        return "chunk", str(row["chunk_uid"]), ()
    if table in ("chunk_locator_extra", "chunk_anchor_extra"):
        return "chunk", str(row["chunk_uid"]), (str(row["field"]),)
    return None


def _check_detail_order(
    parsed: Mapping[str, list[dict[str, Any]]],
    row_uids_by_table: Mapping[str, list[str | None]],
    row_locs_by_table: Mapping[str, list[tuple[str, int]]],
    errors: list[str],
) -> None:
    parent_rank = {
        tbl: {u: idx for idx, u in enumerate(row_uids_by_table.get(tbl, ())) if u is not None}
        for tbl in ("source", "node", "edge", "evidence", "chunk")
    }
    for table, rows in parsed.items():
        if table in TABLE_SPECS or table in SIDE_SPECS or is_union_table(table):
            continue
        last_by_file: dict[str, tuple[int, tuple[Any, ...]]] = {}
        seen_by_file: dict[str, set[tuple[int, tuple[Any, ...]]]] = {}
        for row, (fname, lineno) in zip(rows, row_locs_by_table.get(table, ()), strict=True):
            try:
                spec = _detail_parent_and_key(table, row)
            except (KeyError, ValueError, TypeError):
                continue
            if spec is None:
                continue
            parent_tbl, puid, secondary = spec
            rank = parent_rank[parent_tbl].get(puid)
            if rank is None:
                continue
            key = (rank, secondary)
            seen = seen_by_file.setdefault(fname, set())
            if key in seen:
                errors.append(f"{path_of(fname)}:{lineno}: this row stands in an earlier line too; the next command that writes keeps it once")
            else:
                last = last_by_file.get(fname)
                if last is not None and key < last:
                    errors.append(f"{path_of(fname)}:{lineno}: {OUT_OF_ORDER}")
                seen.add(key)
                last_by_file[fname] = key


def _valid_deleted_item_key(tbl: str, ikey: str) -> bool:
    try:
        if tbl in ("evidence", "review"):
            base, sep, cnt = ikey.rpartition("#")
            if not (sep and cnt.isascii() and cnt.isdigit() and int(cnt) >= 1):
                return False
            parse_row_key(base)
            return True
        parsed_tbl, _ = parse_row_key(ikey)
        return parsed_tbl == tbl
    except ValueError:
        return False


def _encode_deleted_lines(
    deleted_lines: Sequence[Mapping[str, Any]],
    files: dict[str, bytes],
    detail_rows: dict[str, list[dict[str, Any]]],
) -> None:
    del_out = [
        {**{k: v for k, v in dict(line).items() if k not in ("moves", "content")}, DETAIL_SHA: detail_digest("deleted_row", line)}
        for line in deleted_lines
    ]
    files["deleted_row"] = _file_bytes("deleted_row", core_columns("deleted_row"), del_out)
    for line in deleted_lines:
        raw_duid = line.get(UID)
        if raw_duid is None:
            raise ValueError("deleted_row missing uid")
        duid = _uid_text(raw_duid)
        for seq, mv in enumerate(json.loads(str(line.get("moves") or "[]"))):
            detail_rows["deleted_row_move"].append({"deleted_row_uid": duid, "seq": seq, "move_name": str(mv)})
        content = Content.read(line.get("content"))
        seen_meta: set[str] = set()
        for tbl, r in sorted(
            ((t, dict(item)) for t, group in content.rows.items() for item in group),
            key=lambda x: (x[0], _deleted_item_key(x[0], x[1])),
        ):
            ikey = _deleted_item_key(tbl, r)
            seen_meta.add(ikey)
            if tbl in ("evidence", "review"):
                cnt_key = str(r["seq" if tbl == "evidence" else "round"])
                item_uid = content.uids.get(str(r["row_key"]), {}).get(tbl, {}).get(cnt_key)
            else:
                item_uid = content.uids.get(ikey, {}).get("row")
            c_at, u_at = content.times.get(ikey, (None, None))
            w_by, r_by = content.who.get(ikey, (None, None))
            detail_rows["deleted_row_item"].append({
                "deleted_row_uid": duid, "tbl": tbl, "item_key": ikey,
                "item_uid": item_uid, "created_at": c_at, "updated_at": u_at, "written_by": w_by, "reviewed_by": r_by,
            })
            item_fields: list[dict[str, Any]] = []
            for fname, fval in sorted(r.items()):
                if fname in _DEL_JSON_PREFIX:
                    prefix = _DEL_JSON_PREFIX[fname]
                    for sub_k, sub_v in sorted(_parse_obj(fval).items()):
                        vt, vt_s, vi, vr = _encode_scalar(sub_v)
                        item_fields.append({
                            "deleted_row_uid": duid, "tbl": tbl, "item_key": ikey,
                            "field": f"{prefix}{sub_k}", "val_type": vt, "val_text": vt_s, "val_int": vi, "val_real": vr,
                        })
                    continue
                vt, vt_s, vi, vr = _encode_scalar(fval)
                item_fields.append({
                    "deleted_row_uid": duid, "tbl": tbl, "item_key": ikey,
                    "field": str(fname), "val_type": vt, "val_text": vt_s, "val_int": vi, "val_real": vr,
                })
            detail_rows["deleted_row_field"].extend(sorted(item_fields, key=lambda frow: str(frow["field"])))
        for meta_key in sorted((set(content.times) | set(content.who)) - seen_meta):
            c_at, u_at = content.times.get(meta_key, (None, None))
            w_by, r_by = content.who.get(meta_key, (None, None))
            detail_rows["deleted_row_item"].append({
                "deleted_row_uid": duid, "tbl": "__meta__", "item_key": meta_key,
                "item_uid": None, "created_at": c_at, "updated_at": u_at, "written_by": w_by, "reviewed_by": r_by,
            })
        for gap_key, filled_by in sorted(content.filled.items()):
            detail_rows["deleted_row_filled"].append({"deleted_row_uid": duid, "gap_key": str(gap_key), "filled_by": str(filled_by)})
        for seq, mig in enumerate(content.applied):
            detail_rows["deleted_row_migration"].append({"deleted_row_uid": duid, "seq": seq, "migration": str(mig)})


def encode_tables(
    rows_by_table: Mapping[str, Sequence[Mapping[str, Any]]],
    uids_by_table: Mapping[str, Sequence[int | str]],
    *,
    times: Sequence[Mapping[str, Any]] = (),
    notes: Sequence[Mapping[str, Any]] = (),
    deleted_lines: Sequence[Mapping[str, Any]] | None = (),
) -> dict[str, bytes]:
    """Encodes core, subtype, detail, and side tables into normalized `dumps/<name>.sql` bytes (zero `*_json`).

    When `deleted_lines` is `None`, neither `deleted_row` nor any `deleted_row_*` file is emitted so callers
    that did not load deletion contents leave the existing deletion files untouched.
    """
    files: dict[str, bytes] = {}
    detail_rows: dict[str, list[dict[str, Any]]] = {t: [] for t in DETAIL_TABLES}
    node_subs, edge_subs = _encode_core_and_children(rows_by_table, uids_by_table, files, detail_rows)
    _encode_subtypes("node", "node_uid", node_subs, files)
    _encode_subtypes("edge", "edge_uid", edge_subs, files)
    if times:
        files["row_time"] = _file_bytes("row_time", core_columns("row_time"), list(times))
    if notes:
        files["note"] = _file_bytes("note", core_columns("note"), list(notes))
    if deleted_lines is not None and deleted_lines:
        _encode_deleted_lines(deleted_lines, files, detail_rows)
    for dtable in DETAIL_TABLES:
        if deleted_lines is None and dtable.startswith("deleted_row_"):
            continue
        if rows_d := detail_rows[dtable]:
            files[dtable] = _file_bytes(dtable, _FIXED_SCHEMAS[dtable], rows_d)
    return files


def laid_out_files(emitted: Mapping[str, bytes], existing_names: Iterable[str] = ()) -> dict[str, bytes]:
    """Lays out `sqldump-6` table bytes into single files or hash-sharded parts (`table_parts.LIMIT`)."""
    out: dict[str, bytes] = {}
    there_by_tbl = by_table(existing_names)
    for table, data in emitted.items():
        there = there_by_tbl.get(table, [])
        now_digits = max((digits_of(n) for n in there), default=0)
        if now_digits == 0 and len(data) <= table_parts.LIMIT:
            out[table] = data
            continue
        lines = [ln for ln in data.decode("utf-8").removesuffix("\n").split("\n") if ln]
        parts = table_parts.laid_out(table, ((parse_insert(ln, table), ln) for ln in lines), now_digits, FORMAT)
        for name, some in parts.items():
            out[name] = "".join(f"{ln}\n" for ln in some).encode("utf-8")
    return out


def encode_from_state(
    rows: Rows,
    uids: Mapping[Any, int],
    *,
    times: Sequence[Mapping[str, Any]],
    notes: Sequence[Mapping[str, Any]],
    deleted_lines: Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, bytes]:
    """Builds the complete `sqldump-6` file mapping (`name -> bytes`) from explicit post-change state.

    Pass `deleted_lines=None` to omit `deleted_row*` files when existing deletion contents were not loaded.
    """
    rows_by_table = {t: list(rows.table(t)) for t in TABLE_ORDER}
    uids_by_table = {t: [uids[(t, row_pk_tuple(t, r))] for r in rows_by_table[t]] for t in TABLE_ORDER}
    return encode_tables(rows_by_table, uids_by_table, times=times, notes=notes, deleted_lines=deleted_lines)


_MERGE_HINT = "if a git merge finished without a conflict, run: uv run scripts/migrate.py --merge --kb <dir>"


class _TornSink:
    """Formats recovery hints without reading git history and optionally records structured torn rows."""

    def __init__(self, kb_dir: Path | None, torn: list[dict[str, Any]] | None) -> None:
        self.kb_dir = kb_dir
        self.torn = torn

    def hint(self, table: str, key: str | None, row_uid: str | None = None) -> tuple[str, str]:
        return key or "", _MERGE_HINT

    def record(self, table: str, key: str | None, row_uid: str | None, problem: str) -> None:
        if self.torn is not None:
            self.torn.append({"table": table, "key": key, "row_uid": row_uid, "problem": problem})


def _loc_str(loc: tuple[str, int] | None, fallback: str) -> str:
    return f"{path_of(loc[0])}:{loc[1]}" if loc is not None else fallback


def _safe_row_key(table: str, row: Mapping[str, Any], row_uid: str | None) -> str:
    try:
        return row_key_for_row(table, dict(row))
    except (KeyError, ValueError):
        return f"{table} {UID} {row_uid or '?'}"


def _parse_one_file(
    table: str,
    name: str,
    data: bytes,
    *,
    apart: bool,
    forget: bool,
    uids: dict[str, list[int]] | None,
    refuse: Any,
    errors: list[str],
    order: LineOrder | None,
    rows_t: list[dict[str, Any]],
    nums_t: list[int],
    raw_uids_t: list[str | None],
    raw_shas_t: list[str | None] | None,
    locs_t: list[tuple[str, int]],
) -> bool:
    unsorted = False
    text = data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    if text and not text.endswith("\n"):
        errors.append(f"{path_of(name)}: missing trailing newline")
    lines = dump_lines(text)
    of_this_file: list[dict[str, Any]] = []
    for lineno, line in enumerate(lines, start=1):
        if not line:
            refuse(f"{path_of(name)}:{lineno}: blank line not allowed in dump")
            continue
        try:
            row = parse_insert(line, table)
        except ValueError as exc:
            refuse(f"{path_of(name)}:{lineno}: {exc}", exc)
            continue
        if table in ("row_time", "note"):  # the lines of the deletions are divided here and looked at where they are put together
            side_row = {column: value for column, value in row.items() if column != UID}
            if problem := side_problem(table, side_row) or (note_problem(side_row) if table == "note" else ""):
                refuse(f"{path_of(name)}:{lineno}: {problem}")
                continue
        if table in TABLE_SPECS or table in SIDE_SPECS:
            expected_cols = set(core_columns(table))
            row_cols = set(row)
            allowed_without_uid = expected_cols - {UID}
            if row_cols != expected_cols and not ((apart or forget or table == "note") and row_cols == allowed_without_uid):
                refuse(f"{path_of(name)}:{lineno}: unexpected columns for {FORMAT} {table}")
                continue
        if not apart and needs_newer(table, row):
            raise ValueError(
                f"{path_of(table)} holds a link to another knowledge base, which needs a newer version of Gungye Wiki. "
                "Nothing was changed; update Gungye Wiki, then run this again"
            )
        if not apart and (digits := digits_of(name)) > 0:
            try:
                place = file_of_row(table, row, digits)
            except KeyError:
                place = name
            if place != name:
                refuse(f"{path_of(name)}:{lineno}: the row belongs in {path_of(place)}: a merge or a hand put it here")
                continue
        if table in DETAIL_SHA_TABLES and raw_shas_t is not None:
            raw_sha = row.pop(DETAIL_SHA, None)
            if raw_sha is not None and not (isinstance(raw_sha, str) and is_hex(raw_sha, 16)):
                refuse(f"{path_of(name)}:{lineno}: invalid {DETAIL_SHA}")
                continue
        else:
            raw_sha = None
        if table in TABLE_SPECS:
            raw_uid = row.pop(UID, None)
            raw_uid_text = raw_uid if isinstance(raw_uid, str) else None
            if not (apart or forget) and uids is not None:
                if raw_uid_text is None:
                    refuse(f"{path_of(name)}:{lineno}: missing {UID}")
                    continue
                try:
                    nums_t.append(tsid.from_text(raw_uid_text))
                except ValueError as exc:
                    refuse(f"{path_of(name)}:{lineno}: invalid {UID}", exc)
                    continue
            raw_uids_t.append(raw_uid_text)
        elif table == "note" and (apart or forget):
            row.pop(UID, None)
        if raw_shas_t is not None:
            raw_shas_t.append(raw_sha)
        rows_t.append(row)
        locs_t.append((name, lineno))
        of_this_file.append(row)
        if order is not None and (said := order.fault(of_this_file)):
            errors.append(f"{path_of(name)}:{lineno}: {said}")
            unsorted = True
    return unsorted


def _parse_raw_tables(
    files: Mapping[str, bytes],
    *,
    strict: bool,
    apart: bool,
    forget: bool,
    uids: dict[str, list[int]] | None,
    refuse: Any,
    errors: list[str],
) -> tuple[
    dict[str, list[dict[str, Any]]],
    dict[str, list[int]],
    dict[str, list[str | None]],
    dict[str, list[str | None]],
    dict[str, list[tuple[str, int]]],
    dict[str, set[str]],
]:
    parsed: dict[str, list[dict[str, Any]]] = {}
    uid_map: dict[str, list[int]] = {}
    row_uids_by_table: dict[str, list[str | None]] = {}
    row_shas_by_table: dict[str, list[str | None]] = {}
    row_locs_by_table: dict[str, list[tuple[str, int]]] = {}
    unsorted_files: dict[str, set[str]] = {}
    for table, names in by_table(files).items():
        if not is_sqldump6_table(table):
            refuse(f"unknown dump table file: {path_of(names[0])} (written by a newer version? update Gungye Wiki; the file stays as it is)")
            continue
        if not apart and (problem := fault(table, names, FORMAT)):
            refuse(problem)
        rows_t: list[dict[str, Any]] = []
        nums_t: list[int] = []
        raw_uids_t: list[str | None] = []
        raw_shas_t: list[str | None] | None = [] if table in DETAIL_SHA_TABLES else None
        locs_t: list[tuple[str, int]] = []
        for name in names:
            order = LineOrder(table) if table in TABLE_SPECS and not apart else None
            if _parse_one_file(
                table, name, files[name], apart=apart, forget=forget, uids=uids,
                refuse=refuse, errors=errors, order=order,
                rows_t=rows_t, nums_t=nums_t, raw_uids_t=raw_uids_t, raw_shas_t=raw_shas_t, locs_t=locs_t,
            ):
                unsorted_files.setdefault(table, set()).add(name)
        if len(names) > 1 and not apart and table in TABLE_SPECS and len(rows_t) == len(locs_t):
            order_idx = sorted(range(len(rows_t)), key=lambda i: in_order(table, rows_t[i]))
            rows_t = [rows_t[i] for i in order_idx]
            locs_t = [locs_t[i] for i in order_idx]
            raw_uids_t = [raw_uids_t[i] for i in order_idx]
            if raw_shas_t is not None and len(raw_shas_t) == len(order_idx):
                raw_shas_t = [raw_shas_t[i] for i in order_idx]
            if uids is not None and not (apart or forget) and len(nums_t) == len(order_idx):
                nums_t = [nums_t[i] for i in order_idx]
        parsed[table] = rows_t
        row_locs_by_table[table] = locs_t
        if raw_shas_t is not None:
            row_shas_by_table[table] = raw_shas_t
        if table in TABLE_SPECS:
            row_uids_by_table[table] = raw_uids_t
            if uids is not None and not (apart or forget):
                uid_map[table] = nums_t
    return parsed, uid_map, row_uids_by_table, row_shas_by_table, row_locs_by_table, unsorted_files


def _active_deleted(
    deleted_rows: Sequence[dict[str, Any]],
    kb_dir: Path | None,
) -> tuple[dict[tuple[str, str], dict[str, Any]], frozenset[str]]:
    """Returns `(by_uid, active_keys)` for actively deleted rows (odd max `n`).

    `by_uid` maps `(table, item_uid)` -> latest deleted row dict (for `DELETED` keys only,
    so live restored rows never inherit cleared optional fields). `active_keys` holds all
    non-`LIVE` keys (`DELETED` and `PURGED`).
    """
    if not deleted_rows:
        return {}, frozenset()
    try:
        moves = deleted._moves(kb_dir, deleted_rows) if kb_dir is not None else []
        dels = Deletions(deleted_rows, moves)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        return {}, frozenset()
    active_keys = dels.keys()
    by_uid: dict[tuple[str, str], dict[str, Any]] = {}
    for key in sorted(active_keys):
        if dels.status(key) != DELETED:
            continue
        for entry in dels.holding(key):
            for tbl, row, item_uid in entry.content.numbered():
                if item_uid is not None:
                    by_uid[(tbl, str(item_uid))] = dict(row)
    return by_uid, active_keys


def _build_parent_info(
    parsed: Mapping[str, list[dict[str, Any]]],
    row_uids_by_table: Mapping[str, list[str | None]],
    row_locs_by_table: Mapping[str, list[tuple[str, int]]],
) -> dict[str, dict[str, tuple[str, int, str, str]]]:
    info: dict[str, dict[str, tuple[str, int, str, str]]] = {}
    for tbl in ("source", "node", "edge", "evidence", "chunk"):
        kind_col = "type" if tbl == "node" else ("rel" if tbl == "edge" else "")
        rows = parsed.get(tbl, ())
        uids = row_uids_by_table.get(tbl, ())
        locs = row_locs_by_table.get(tbl, ())
        entry: dict[str, tuple[str, int, str, str]] = {}
        for row, row_uid, loc in zip(rows, uids, locs, strict=True):
            if row_uid is not None:
                entry[row_uid] = (loc[0], loc[1], _safe_row_key(tbl, row, row_uid), str(row.get(kind_col, "")) if kind_col else "")
        info[tbl] = entry
    return info


def _append_reconstructed(
    parent_tbl: str,
    puid: str,
    base_row: dict[str, Any],
    parsed: dict[str, list[dict[str, Any]]],
    row_uids_by_table: dict[str, list[str | None]],
    uid_map: dict[str, list[int]],
    row_locs_by_table: dict[str, list[tuple[str, int]]],
    parent_sets: dict[str, set[str]],
    parent_info: dict[str, dict[str, tuple[str, int, str, str]]],
    uids: dict[str, list[int]] | None,
    apart: bool,
    forget: bool,
    loc: tuple[str, int],
    row_shas_by_table: dict[str, list[str | None]] | None = None,
) -> None:
    parsed.setdefault(parent_tbl, []).append(base_row)
    row_uids_by_table.setdefault(parent_tbl, []).append(puid)
    row_locs_by_table.setdefault(parent_tbl, []).append(loc)
    if row_shas_by_table is not None and parent_tbl in DETAIL_SHA_TABLES:
        row_shas_by_table.setdefault(parent_tbl, []).append(None)
    if uids is not None and not (apart or forget):
        uid_map.setdefault(parent_tbl, []).append(tsid.from_text(puid))
    parent_sets[parent_tbl].add(puid)
    kind_col = "type" if parent_tbl == "node" else ("rel" if parent_tbl == "edge" else "")
    parent_info[parent_tbl][puid] = (loc[0], loc[1], _safe_row_key(parent_tbl, base_row, puid), str(base_row.get(kind_col, "")) if kind_col else "")


def _check_child_loc(
    child_tbl: str,
    parent_tbl: str,
    puid: str,
    loc: tuple[str, int],
    seen: dict[Any, tuple[int, Any]],
    key: Any,
    val: Any,
    parent_sets: Mapping[str, set[str]],
    parent_info: Mapping[str, Mapping[str, tuple[str, int, str, str]]],
    active_by_uid: Mapping[tuple[str, str], dict[str, Any]],
    refuse: Any,
    sink: _TornSink,
) -> str:
    """Returns `'live'`, `'orphan_del'`, or `''` (refused or identical duplicate skipped)."""
    if puid in parent_sets[parent_tbl] or (parent_tbl, puid) in active_by_uid:
        if key in seen:
            first_line, first_val = seen[key]
            if first_val == val:
                return ""
            refuse(say_differently(loc[0], f"the {parent_tbl} {puid}", first_line - 1, loc[1] - 1))
            return ""
        seen[key] = (loc[1], val)
        return "live" if puid in parent_sets[parent_tbl] else "orphan_del"
    rkey, hint = sink.hint(parent_tbl, None, puid)
    label = f"{rkey} " if rkey else ""
    msg = f"{_loc_str(loc, child_tbl)}: {label}orphan row for missing {parent_tbl} {UID} {puid}; {hint}"
    sink.record(parent_tbl, rkey or None, puid, msg)
    refuse(msg)
    return ""


def _rehydrate_sources(
    parsed: dict[str, list[dict[str, Any]]],
    row_uids_by_table: dict[str, list[str | None]],
    row_locs_by_table: dict[str, list[tuple[str, int]]],
    parent_sets: dict[str, set[str]],
    parent_info: dict[str, dict[str, tuple[str, int, str, str]]],
    active_by_uid: Mapping[tuple[str, str], dict[str, Any]],
    uid_map: dict[str, list[int]],
    uids: dict[str, list[int]] | None,
    apart: bool,
    forget: bool,
    refuse: Any,
    sink: _TornSink,
    detail_locs: dict[tuple[str, str], list[tuple[str, int]]],
    row_shas_by_table: dict[str, list[str | None]],
) -> None:
    src_settings: dict[str, list[dict[str, Any]]] = {}
    orphan_settings: dict[str, list[dict[str, Any]]] = {}
    orphan_locs: dict[str, tuple[str, int]] = {}
    seen_src_setting: dict[tuple[str, int], tuple[int, Any]] = {}
    for row, loc in zip(parsed.pop("source_setting", ()), row_locs_by_table.pop("source_setting", ()), strict=True):
        suid = str(row["source_uid"])
        mode = _check_child_loc(
            "source_setting", "source", suid, loc, seen_src_setting, (suid, int(row["entry_id"])), row,
            parent_sets, parent_info, active_by_uid, refuse, sink,
        )
        if mode == "live":
            src_settings.setdefault(suid, []).append(row)
            detail_locs.setdefault(("source", suid), []).append(loc)
        elif mode == "orphan_del":
            orphan_settings.setdefault(suid, []).append(row)
            orphan_locs.setdefault(suid, loc)
    for row, src_uid in zip(parsed.get("source", ()), row_uids_by_table.get("source", ()), strict=True):
        live = _decode_tree(src_settings.get(src_uid, ())) if src_uid is not None else {}
        if src_uid is not None and ("source", src_uid) in active_by_uid:
            merged = {**_parse_obj(active_by_uid[("source", src_uid)].get("settings_json")), **live}
            row["settings_json"] = canonical_json(merged)
        else:
            row["settings_json"] = canonical_json(live)
    for suid in sorted(orphan_settings):
        base_row = dict(active_by_uid[("source", suid)])
        merged = {**_parse_obj(base_row.get("settings_json")), **_decode_tree(orphan_settings[suid])}
        base_row["settings_json"] = canonical_json(merged)
        _append_reconstructed(
            "source", suid, base_row, parsed, row_uids_by_table, uid_map, row_locs_by_table,
            parent_sets, parent_info, uids, apart, forget, orphan_locs[suid], row_shas_by_table,
        )


def _collect_subtype_rows(
    parsed: dict[str, list[dict[str, Any]]],
    row_locs_by_table: dict[str, list[tuple[str, int]]],
    *,
    parent_tbl: str,
    fk_col: str,
    extra_tbl: str,
    is_sub: Any,
    always_set: bool,
    parent_sets: Mapping[str, set[str]],
    parent_info: Mapping[str, Mapping[str, tuple[str, int, str, str]]],
    active_by_uid: Mapping[tuple[str, str], dict[str, Any]],
    refuse: Any,
    sink: _TornSink,
    detail_locs: dict[tuple[str, str], list[tuple[str, int]]],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, tuple[str, int]]]:
    attrs_by_uid: dict[str, dict[str, Any]] = {}
    orphan_attrs: dict[str, dict[str, Any]] = {}
    orphan_locs: dict[str, tuple[str, int]] = {}
    seen_sub: dict[str, tuple[int, tuple[str, dict[str, Any]]]] = {}
    seen_extra: dict[tuple[str, str], tuple[int, Any]] = {}
    for tbl in [t for t in list(parsed) if is_sub(t)]:
        for sub, loc in zip(parsed.pop(tbl), row_locs_by_table.pop(tbl, ()), strict=True):
            puid = str(sub.pop(fk_col))
            vals = {k: v for k, v in sub.items() if v is not None}
            if puid in parent_sets[parent_tbl] or (parent_tbl, puid) in active_by_uid:
                if puid in seen_sub:
                    first_line, (first_tbl, first_vals) = seen_sub[puid]
                    if first_tbl == tbl and first_vals == vals:
                        continue
                    if first_tbl != tbl:
                        pkey = parent_info[parent_tbl].get(puid, ("", 0, f"{parent_tbl} {UID} {puid}", ""))[2]
                        rkey, hint = sink.hint(parent_tbl, pkey, puid)
                        msg = (
                            f"{_loc_str(loc, tbl)}: {pkey} ({parent_tbl} {UID} {puid}): duplicate child row in {tbl} "
                            f"(conflicts with {first_tbl}); {hint}"
                        )
                        sink.record(parent_tbl, rkey or pkey, puid, msg)
                        refuse(msg)
                    else:
                        refuse(say_differently(loc[0], f"the {parent_tbl} {puid}", first_line - 1, loc[1] - 1))
                    continue
                seen_sub[puid] = (loc[1], (tbl, vals))
                if puid in parent_sets[parent_tbl]:
                    detail_locs.setdefault((parent_tbl, puid), []).append(loc)
                    if always_set or vals:
                        attrs_by_uid[puid] = vals
                else:
                    orphan_attrs.setdefault(puid, {}).update(vals)
                    orphan_locs.setdefault(puid, loc)
            else:
                rkey, hint = sink.hint(parent_tbl, None, puid)
                label = f"{rkey} " if rkey else ""
                msg = f"{_loc_str(loc, tbl)}: {label}orphan row for missing {parent_tbl} {UID} {puid}; {hint}"
                sink.record(parent_tbl, rkey or None, puid, msg)
                refuse(msg)
    for row, loc in zip(parsed.pop(extra_tbl, ()), row_locs_by_table.pop(extra_tbl, ()), strict=True):
        puid, field = str(row[fk_col]), str(row["field"])
        try:
            decoded = _decode_scalar(str(row["val_type"]), row["val_text"], row["val_int"], row["val_real"])
        except (ValueError, TypeError, RecursionError):
            refuse(f"{_loc_str(loc, extra_tbl)}: invalid value")
            continue
        mode = _check_child_loc(
            extra_tbl, parent_tbl, puid, loc, seen_extra, (puid, field), decoded,
            parent_sets, parent_info, active_by_uid, refuse, sink,
        )
        if mode == "live":
            attrs_by_uid.setdefault(puid, {})[field] = decoded
            detail_locs.setdefault((parent_tbl, puid), []).append(loc)
        elif mode == "orphan_del":
            orphan_attrs.setdefault(puid, {})[field] = decoded
            orphan_locs.setdefault(puid, loc)
    return attrs_by_uid, orphan_attrs, orphan_locs


def _collect_node_child_tables(
    parsed: dict[str, list[dict[str, Any]]],
    row_locs_by_table: dict[str, list[tuple[str, int]]],
    *,
    parent_sets: Mapping[str, set[str]],
    parent_info: Mapping[str, Mapping[str, tuple[str, int, str, str]]],
    active_by_uid: Mapping[tuple[str, str], dict[str, Any]],
    refuse: Any,
    sink: _TornSink,
    detail_locs: dict[tuple[str, str], list[tuple[str, int]]],
    attrs_by_uid: dict[str, dict[str, Any]],
    orphan_attrs: dict[str, dict[str, Any]],
    orphan_locs: dict[str, tuple[str, int]],
) -> None:
    sigs_live: dict[str, list[SigRow]] = {}
    sigs_orph: dict[str, list[SigRow]] = {}
    params_live: dict[str, list[ParamRow]] = {}
    params_orph: dict[str, list[ParamRow]] = {}
    seen_sig: dict[tuple[str, int], tuple[int, Any]] = {}
    seen_param: dict[tuple[str, int, int], tuple[int, Any]] = {}
    for row, loc in zip(parsed.pop("node_function_signature", ()), row_locs_by_table.pop("node_function_signature", ()), strict=True):
        puid = str(row["node_uid"])
        val: SigRow = (int(row["n"]), None if row["returns"] is None else str(row["returns"]))
        mode = _check_child_loc("node_function_signature", "node", puid, loc, seen_sig, (puid, val[0]), val, parent_sets, parent_info, active_by_uid, refuse, sink)
        if mode == "live":
            sigs_live.setdefault(puid, []).append(val)
            detail_locs.setdefault(("node", puid), []).append(loc)
        elif mode == "orphan_del":
            sigs_orph.setdefault(puid, []).append(val)
            orphan_locs.setdefault(puid, loc)
    for row, loc in zip(parsed.pop("node_function_param", ()), row_locs_by_table.pop("node_function_param", ()), strict=True):
        puid = str(row["node_uid"])
        pval: ParamRow = (int(row["n"]), int(row["seq"]), str(row["name"]), None if row["type"] is None else str(row["type"]), int(row["optional"]), int(row["keywords"]), int(row["variadic"]))
        mode = _check_child_loc("node_function_param", "node", puid, loc, seen_param, (puid, pval[0], pval[1]), pval, parent_sets, parent_info, active_by_uid, refuse, sink)
        if mode == "live":
            params_live.setdefault(puid, []).append(pval)
            detail_locs.setdefault(("node", puid), []).append(loc)
        elif mode == "orphan_del":
            params_orph.setdefault(puid, []).append(pval)
            orphan_locs.setdefault(puid, loc)
    for target, smap, pmap in ((attrs_by_uid, sigs_live, params_live), (orphan_attrs, sigs_orph, params_orph)):
        for puid in sorted(smap.keys() | pmap.keys()):
            try:
                target.setdefault(puid, {})["signature"] = decode_signature(smap.get(puid, ()), pmap.get(puid, ()))
            except ValueError as exc:
                rkey, hint = sink.hint("node", None, puid)
                msg = f"node_function_signature: {rkey + ' ' if rkey else ''}({UID} {puid}): {exc}; {hint}"
                sink.record("node", rkey or None, puid, msg)
                refuse(msg)
    cands_live: dict[str, list[tuple[int, str]]] = {}
    cands_orph: dict[str, list[tuple[int, str]]] = {}
    seen_cand: dict[tuple[str, int], tuple[int, Any]] = {}
    for row, loc in zip(parsed.pop("node_gap_candidate", ()), row_locs_by_table.pop("node_gap_candidate", ()), strict=True):
        puid = str(row["node_uid"])
        cval = (int(row["seq"]), str(row["candidate"]))
        mode = _check_child_loc("node_gap_candidate", "node", puid, loc, seen_cand, (puid, cval[0]), cval, parent_sets, parent_info, active_by_uid, refuse, sink)
        if mode == "live":
            cands_live.setdefault(puid, []).append(cval)
            detail_locs.setdefault(("node", puid), []).append(loc)
        elif mode == "orphan_del":
            cands_orph.setdefault(puid, []).append(cval)
            orphan_locs.setdefault(puid, loc)
    for target, cmap in ((attrs_by_uid, cands_live), (orphan_attrs, cands_orph)):
        for puid, items in sorted(cmap.items()):
            target.setdefault(puid, {})["candidates"] = decode_gap_candidates(items)
    _collect_table_index_children(
        parsed, row_locs_by_table, parent_sets=parent_sets, parent_info=parent_info,
        active_by_uid=active_by_uid, refuse=refuse, sink=sink, detail_locs=detail_locs,
        attrs_by_uid=attrs_by_uid, orphan_attrs=orphan_attrs, orphan_locs=orphan_locs,
    )


def _collect_table_index_children(
    parsed: dict[str, list[dict[str, Any]]],
    row_locs_by_table: dict[str, list[tuple[str, int]]],
    *,
    parent_sets: Mapping[str, set[str]],
    parent_info: Mapping[str, Mapping[str, tuple[str, int, str, str]]],
    active_by_uid: Mapping[tuple[str, str], dict[str, Any]],
    refuse: Any,
    sink: _TornSink,
    detail_locs: dict[tuple[str, str], list[tuple[str, int]]],
    attrs_by_uid: dict[str, dict[str, Any]],
    orphan_attrs: dict[str, dict[str, Any]],
    orphan_locs: dict[str, tuple[str, int]],
) -> None:
    keys_live: dict[str, list[TableKeyRow]] = {}
    keys_orph: dict[str, list[TableKeyRow]] = {}
    cols_live: dict[str, list[TableKeyColRow]] = {}
    cols_orph: dict[str, list[TableKeyColRow]] = {}
    seen_tk: dict[tuple[str, int], tuple[int, Any]] = {}
    seen_tc: dict[tuple[str, int, int], tuple[int, Any]] = {}
    for row, loc in zip(parsed.pop("node_table_key", ()), row_locs_by_table.pop("node_table_key", ()), strict=True):
        puid = str(row["node_uid"])
        kval: TableKeyRow = (int(row["seq"]), str(row["kind"]), str(row["name"]))
        mode = _check_child_loc("node_table_key", "node", puid, loc, seen_tk, (puid, kval[0]), kval, parent_sets, parent_info, active_by_uid, refuse, sink)
        if mode == "live":
            keys_live.setdefault(puid, []).append(kval)
            detail_locs.setdefault(("node", puid), []).append(loc)
        elif mode == "orphan_del":
            keys_orph.setdefault(puid, []).append(kval)
            orphan_locs.setdefault(puid, loc)
    for row, loc in zip(parsed.pop("node_table_key_column", ()), row_locs_by_table.pop("node_table_key_column", ()), strict=True):
        puid = str(row["node_uid"])
        cval: TableKeyColRow = (int(row["key_seq"]), int(row["seq"]), str(row["column"]))
        mode = _check_child_loc("node_table_key_column", "node", puid, loc, seen_tc, (puid, cval[0], cval[1]), cval, parent_sets, parent_info, active_by_uid, refuse, sink)
        if mode == "live":
            cols_live.setdefault(puid, []).append(cval)
            detail_locs.setdefault(("node", puid), []).append(loc)
        elif mode == "orphan_del":
            cols_orph.setdefault(puid, []).append(cval)
            orphan_locs.setdefault(puid, loc)
    for target, kmap, cmap in ((attrs_by_uid, keys_live, cols_live), (orphan_attrs, keys_orph, cols_orph)):
        for puid in sorted(kmap.keys() | cmap.keys()):
            try:
                target.setdefault(puid, {})["indexes"] = decode_table_indexes(kmap.get(puid, ()), cmap.get(puid, ()))
            except ValueError as exc:
                rkey, hint = sink.hint("node", None, puid)
                msg = f"node_table_key: {rkey + ' ' if rkey else ''}({UID} {puid}): {exc}; {hint}"
                sink.record("node", rkey or None, puid, msg)
                refuse(msg)
    idx_live: dict[tuple[str, str], list[tuple[int, str, str]]] = {}
    idx_orph: dict[tuple[str, str], list[tuple[int, str, str]]] = {}
    seen_ie: dict[tuple[str, str, int], tuple[int, Any]] = {}
    for row, loc in zip(parsed.pop("node_source_index_entry", ()), row_locs_by_table.pop("node_source_index_entry", ()), strict=True):
        puid, lname = str(row["node_uid"]), str(row["list"])
        if lname not in CHILD_ATTR_FIELDS["source_index"]:
            refuse(f"{_loc_str(loc, 'node_source_index_entry')}: invalid list {lname!r}")
            continue
        eval_t = (int(row["seq"]), str(row["name"]), str(row["value"]))
        mode = _check_child_loc("node_source_index_entry", "node", puid, loc, seen_ie, (puid, lname, eval_t[0]), eval_t, parent_sets, parent_info, active_by_uid, refuse, sink)
        if mode == "live":
            idx_live.setdefault((puid, lname), []).append(eval_t)
            detail_locs.setdefault(("node", puid), []).append(loc)
        elif mode == "orphan_del":
            idx_orph.setdefault((puid, lname), []).append(eval_t)
            orphan_locs.setdefault(puid, loc)
    for target, imap in ((attrs_by_uid, idx_live), (orphan_attrs, idx_orph)):
        for (puid, lname), entries in sorted(imap.items()):
            try:
                target.setdefault(puid, {})[lname] = decode_source_index_list(lname, entries)
            except ValueError as exc:
                rkey, hint = sink.hint("node", None, puid)
                msg = f"node_source_index_entry: {rkey + ' ' if rkey else ''}({UID} {puid}): {exc}; {hint}"
                sink.record("node", rkey or None, puid, msg)
                refuse(msg)


def _rehydrate_subtype_table(
    parsed: dict[str, list[dict[str, Any]]],
    row_uids_by_table: dict[str, list[str | None]],
    row_locs_by_table: dict[str, list[tuple[str, int]]],
    *,
    parent_tbl: str,
    fk_col: str,
    extra_tbl: str,
    is_sub: Any,
    always_set: bool,
    parent_sets: dict[str, set[str]],
    parent_info: dict[str, dict[str, tuple[str, int, str, str]]],
    active_by_uid: Mapping[tuple[str, str], dict[str, Any]],
    uid_map: dict[str, list[int]],
    uids: dict[str, list[int]] | None,
    apart: bool,
    forget: bool,
    refuse: Any,
    sink: _TornSink,
    detail_locs: dict[tuple[str, str], list[tuple[str, int]]],
    row_shas_by_table: dict[str, list[str | None]],
) -> None:
    attrs_by_uid, orphan_attrs, orphan_locs = _collect_subtype_rows(
        parsed, row_locs_by_table, parent_tbl=parent_tbl, fk_col=fk_col, extra_tbl=extra_tbl,
        is_sub=is_sub, always_set=always_set, parent_sets=parent_sets, parent_info=parent_info,
        active_by_uid=active_by_uid, refuse=refuse, sink=sink, detail_locs=detail_locs,
    )
    if parent_tbl == "node":
        _collect_node_child_tables(
            parsed, row_locs_by_table, parent_sets=parent_sets, parent_info=parent_info,
            active_by_uid=active_by_uid, refuse=refuse, sink=sink, detail_locs=detail_locs,
            attrs_by_uid=attrs_by_uid, orphan_attrs=orphan_attrs, orphan_locs=orphan_locs,
        )
    for row, row_uid in zip(parsed.get(parent_tbl, ()), row_uids_by_table.get(parent_tbl, ()), strict=True):
        live = attrs_by_uid.get(row_uid, {}) if row_uid is not None else {}
        if row_uid is not None and (parent_tbl, row_uid) in active_by_uid:
            merged = {**_parse_obj(active_by_uid[(parent_tbl, row_uid)].get("attrs_json")), **live}
            if always_set or merged:
                row["attrs_json"] = canonical_json(merged)
        elif always_set:
            row["attrs_json"] = canonical_json(live)
        elif row_uid is not None and row_uid in attrs_by_uid:
            row["attrs_json"] = canonical_json(live)
    for puid in sorted(orphan_attrs):
        base_row = dict(active_by_uid[(parent_tbl, puid)])
        merged = {**_parse_obj(base_row.get("attrs_json")), **orphan_attrs[puid]}
        if always_set or merged:
            base_row["attrs_json"] = canonical_json(merged)
        else:
            base_row.pop("attrs_json", None)
        _append_reconstructed(
            parent_tbl, puid, base_row, parsed, row_uids_by_table, uid_map, row_locs_by_table,
            parent_sets, parent_info, uids, apart, forget, orphan_locs[puid], row_shas_by_table,
        )


def _collect_loc_anc(
    parsed: dict[str, list[dict[str, Any]]],
    row_locs_by_table: dict[str, list[tuple[str, int]]],
    *,
    parent_tbl: str,
    parent_sets: Mapping[str, set[str]],
    parent_info: Mapping[str, Mapping[str, tuple[str, int, str, str]]],
    active_by_uid: Mapping[tuple[str, str], dict[str, Any]],
    refuse: Any,
    sink: _TornSink,
    detail_locs: dict[tuple[str, str], list[tuple[str, int]]],
) -> tuple[
    dict[str, dict[str, Any]],
    dict[str, dict[str, Any]],
    set[str],
    set[str],
    dict[str, dict[str, Any]],
    dict[str, dict[str, Any]],
    dict[str, tuple[str, int]],
]:
    fk_col = f"{parent_tbl}_uid"
    loc_tbl, anc_tbl = f"{parent_tbl}_locator", f"{parent_tbl}_anchor"
    loc_data: dict[str, dict[str, Any]] = {}
    anc_data: dict[str, dict[str, Any]] = {}
    orphan_loc: dict[str, dict[str, Any]] = {}
    orphan_anc: dict[str, dict[str, Any]] = {}
    orphan_locs: dict[str, tuple[str, int]] = {}
    seen_loc: dict[str, tuple[int, Any]] = {}
    seen_loc_x: dict[tuple[str, str], tuple[int, Any]] = {}
    seen_anc: dict[str, tuple[int, Any]] = {}
    seen_anc_x: dict[tuple[str, str], tuple[int, Any]] = {}
    for base_tbl, seen, live_map, orph_map in (
        (loc_tbl, seen_loc, loc_data, orphan_loc),
        (anc_tbl, seen_anc, anc_data, orphan_anc),
    ):
        for row, loc in zip(parsed.pop(base_tbl, ()), row_locs_by_table.pop(base_tbl, ()), strict=True):
            puid = str(row.pop(fk_col))
            vals = {c: v for c, v in row.items() if v is not None}
            mode = _check_child_loc(
                base_tbl, parent_tbl, puid, loc, seen, puid, vals,
                parent_sets, parent_info, active_by_uid, refuse, sink,
            )
            if mode == "live":
                live_map[puid] = vals
                detail_locs.setdefault((parent_tbl, puid), []).append(loc)
            elif mode == "orphan_del":
                orph_map[puid] = vals
                orphan_locs.setdefault(puid, loc)
    has_loc = set(loc_data)
    has_anc = set(anc_data)
    for ext_tbl, seen_x, live_map, orph_map in (
        (f"{loc_tbl}_extra", seen_loc_x, loc_data, orphan_loc),
        (f"{anc_tbl}_extra", seen_anc_x, anc_data, orphan_anc),
    ):
        for row, loc in zip(parsed.pop(ext_tbl, ()), row_locs_by_table.pop(ext_tbl, ()), strict=True):
            puid, field = str(row[fk_col]), str(row["field"])
            try:
                val = _decode_scalar(str(row["val_type"]), row["val_text"], row["val_int"], row["val_real"])
            except (ValueError, TypeError, RecursionError):
                refuse(f"{_loc_str(loc, ext_tbl)}: invalid value")
                continue
            mode = _check_child_loc(
                ext_tbl, parent_tbl, puid, loc, seen_x, (puid, field), val,
                parent_sets, parent_info, active_by_uid, refuse, sink,
            )
            if mode == "live":
                live_map.setdefault(puid, {})[field] = val
                detail_locs.setdefault((parent_tbl, puid), []).append(loc)
            elif mode == "orphan_del":
                orph_map.setdefault(puid, {})[field] = val
                orphan_locs.setdefault(puid, loc)
    return loc_data, anc_data, has_loc, has_anc, orphan_loc, orphan_anc, orphan_locs


def _rehydrate_locator_anchor(
    parsed: dict[str, list[dict[str, Any]]],
    row_uids_by_table: dict[str, list[str | None]],
    row_locs_by_table: dict[str, list[tuple[str, int]]],
    *,
    parent_tbl: str,
    parent_sets: dict[str, set[str]],
    parent_info: dict[str, dict[str, tuple[str, int, str, str]]],
    active_by_uid: Mapping[tuple[str, str], dict[str, Any]],
    owners: _Owners | None,
    uid_map: dict[str, list[int]],
    uids: dict[str, list[int]] | None,
    apart: bool,
    forget: bool,
    refuse: Any,
    sink: _TornSink,
    detail_locs: dict[tuple[str, str], list[tuple[str, int]]],
    row_shas_by_table: dict[str, list[str | None]],
) -> None:
    loc_tbl, anc_tbl = f"{parent_tbl}_locator", f"{parent_tbl}_anchor"
    loc_data, anc_data, has_loc, has_anc, orphan_loc, orphan_anc, orphan_locs = _collect_loc_anc(
        parsed, row_locs_by_table, parent_tbl=parent_tbl,
        parent_sets=parent_sets, parent_info=parent_info, active_by_uid=active_by_uid, refuse=refuse,
        sink=sink, detail_locs=detail_locs,
    )
    rows_p = parsed.get(parent_tbl, ())
    uids_p = row_uids_by_table.get(parent_tbl, ())
    locs_p = row_locs_by_table.get(parent_tbl, ())
    for row, row_uid, loc in zip(rows_p, uids_p, locs_p, strict=True):
        if row_uid is None:
            refuse(f"{_loc_str(loc, parent_tbl)}: {parent_tbl} row missing {UID}")
            row["locator_json"] = "{}"
            row["anchor_json"] = "{}"
            if parent_tbl == "chunk":
                row["text"] = None
            continue
        if (parent_tbl, row_uid) in active_by_uid:
            del_row = active_by_uid[(parent_tbl, row_uid)]
            row["locator_json"] = canonical_json({**_parse_obj(del_row.get("locator_json")), **loc_data.get(row_uid, {})})
            row["anchor_json"] = canonical_json({**_parse_obj(del_row.get("anchor_json")), **anc_data.get(row_uid, {})})
        elif owners is not None and owners.find(parent_tbl, row) is not None:
            row["locator_json"] = canonical_json(loc_data.get(row_uid, {}))
            row["anchor_json"] = canonical_json(anc_data.get(row_uid, {}))
        else:
            pkey = parent_info[parent_tbl].get(row_uid, ("", 0, _safe_row_key(parent_tbl, row, row_uid), ""))[2]
            if row_uid not in has_loc:
                rkey, hint = sink.hint(parent_tbl, pkey, row_uid)
                msg = f"{_loc_str(loc, parent_tbl)}: {pkey} ({parent_tbl} {UID} {row_uid}): missing {loc_tbl}; {hint}"
                sink.record(parent_tbl, rkey or pkey, row_uid, msg)
                refuse(msg)
            if row_uid not in has_anc:
                rkey, hint = sink.hint(parent_tbl, pkey, row_uid)
                msg = f"{_loc_str(loc, parent_tbl)}: {pkey} ({parent_tbl} {UID} {row_uid}): missing {anc_tbl}; {hint}"
                sink.record(parent_tbl, rkey or pkey, row_uid, msg)
                refuse(msg)
            row["locator_json"] = canonical_json(loc_data.get(row_uid, {}))
            row["anchor_json"] = canonical_json(anc_data.get(row_uid, {}))
        if parent_tbl == "chunk":
            row["text"] = None
    for puid in sorted(orphan_loc.keys() | orphan_anc.keys()):
        base_row = dict(active_by_uid[(parent_tbl, puid)])
        base_row["locator_json"] = canonical_json({**_parse_obj(base_row.get("locator_json")), **orphan_loc.get(puid, {})})
        base_row["anchor_json"] = canonical_json({**_parse_obj(base_row.get("anchor_json")), **orphan_anc.get(puid, {})})
        if parent_tbl == "chunk":
            base_row["text"] = None
        _append_reconstructed(
            parent_tbl, puid, base_row, parsed, row_uids_by_table, uid_map, row_locs_by_table,
            parent_sets, parent_info, uids, apart, forget, orphan_locs[puid], row_shas_by_table,
        )


def _live_row_sets(
    parsed: Mapping[str, list[dict[str, Any]]],
    row_uids_by_table: Mapping[str, list[str | None]],
) -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
    live_uids: set[tuple[str, str]] = set()
    live_keys: set[tuple[str, str]] = set()
    for tbl in TABLE_SPECS:
        rows = parsed.get(tbl, ())
        uids_t = row_uids_by_table.get(tbl, ())
        for row, ruid in zip(rows, uids_t, strict=True):
            if ruid is not None:
                live_uids.add((tbl, ruid))
            try:
                live_keys.add((tbl, _deleted_item_key(tbl, row)))
            except (KeyError, ValueError, TypeError):
                continue
    return live_uids, live_keys


def _handle_del_orphan(
    child_tbl: str,
    loc: tuple[str, int],
    *,
    is_live: bool,
    msg_live: str,
    msg_lost: str,
    errors: list[str],
    refuse: Any,
) -> None:
    if is_live:
        errors.append(f"{_loc_str(loc, child_tbl)}: {msg_live}")
    else:
        refuse(f"{_loc_str(loc, child_tbl)}: {msg_lost}")


def _del_seq_of(child_tbl: str, raw: Any, loc: tuple[str, int], refuse: Any) -> int | None:
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        refuse(f"{_loc_str(loc, child_tbl)}: seq is not a number")
        return None
    return raw


def _del_item_live(tbl: str, ikey: str, item_uid: Any, get_live: Any) -> bool:
    if tbl == "__meta__":
        return False
    lu, lk = get_live()
    return (item_uid is not None and (tbl, str(item_uid)) in lu) or (tbl, ikey) in lk


def _purged_row_keys(deleted_rows: Sequence[Mapping[str, Any]], kb_dir: Path | None) -> tuple[set[str], list[Any]]:
    from gungye_wiki.domain.removal import _moved_key, follow

    if not any(r.get("purged_at") and r.get("row_key") for r in deleted_rows):
        return set(), []
    moves: list[Any] = []
    if kb_dir is not None:
        try:
            moves = deleted._moves(kb_dir, [dict(r) for r in deleted_rows])
        except (ValueError, KeyError, TypeError, AttributeError, IndexError):
            moves = []
    purged: set[str] = set()
    for r in deleted_rows:
        if r.get("purged_at") and r.get("row_key"):
            rk = str(r["row_key"])
            purged.add(rk)
            if moves:
                try:
                    purged.add(_moved_key(rk, follow(moves, json.loads(str(r.get("moves") or "[]")))))
                except (ValueError, KeyError, TypeError):
                    pass
    return purged, moves


def _has_purge_mark(row: Mapping[str, Any], purged_keys: set[str], moves: Sequence[Any]) -> bool:
    if row.get("purged_at"):
        return True
    rk = str(row.get("row_key") or "")
    if not rk or not purged_keys:
        return False
    if rk in purged_keys:
        return True
    from gungye_wiki.domain.removal import _moved_key, follow

    cands = [rk]
    if moves:
        try:
            cands.append(_moved_key(rk, follow(moves, json.loads(str(row.get("moves") or "[]")))))
        except (ValueError, KeyError, TypeError):
            pass
    for cand in cands:
        if cand in purged_keys:
            return True
        try:
            tbl, pk = parse_row_key(cand)
        except ValueError:
            continue
        if tbl == "edge" and (f"node:{pk[0]}" in purged_keys or f"node:{pk[2]}" in purged_keys):
            return True
    return False


def _rehydrate_del_children(
    parsed: dict[str, list[dict[str, Any]]],
    row_locs_by_table: dict[str, list[tuple[str, int]]],
    del_parents: set[str],
    get_live: Any,
    errors: list[str],
    refuse: Any,
) -> tuple[
    dict[str, list[tuple[int, str]]],
    dict[str, list[dict[str, Any]]],
    dict[tuple[str, str, str], dict[str, Any]],
    dict[str, dict[str, str]],
    dict[str, list[tuple[int, str]]],
    dict[tuple[str, str, str], tuple[str, int]],
    dict[str, list[tuple[str, int]]],
]:
    del_detail_locs: dict[str, list[tuple[str, int]]] = {}

    def check_del_child(child_tbl: str, duid: str, loc: tuple[str, int], seen: set[Any], key: Any, live_check: Any = None, live_msg: str = "") -> bool:
        if key in seen:
            refuse(f"{_loc_str(loc, child_tbl)}: {child_tbl}: duplicate child row for {key}; {_MERGE_HINT}")
            return False
        if duid not in del_parents:
            _handle_del_orphan(
                child_tbl, loc, is_live=bool(live_check and live_check()), msg_live=live_msg,
                msg_lost=f"orphan row for missing deleted_row {UID} {duid}; {_MERGE_HINT}",
                errors=errors, refuse=refuse,
            )
            return False
        seen.add(key)
        del_detail_locs.setdefault(duid, []).append(loc)
        return True

    del_moves: dict[str, list[tuple[int, str]]] = {}
    del_items: dict[str, list[dict[str, Any]]] = {}
    del_fields: dict[tuple[str, str, str], dict[str, Any]] = {}
    del_filled: dict[str, dict[str, str]] = {}
    del_migs: dict[str, list[tuple[int, str]]] = {}
    item_locs: dict[tuple[str, str, str], tuple[str, int]] = {}
    field_locs: dict[tuple[str, str, str], tuple[str, int]] = {}
    seen_dm: set[tuple[str, int]] = set()
    seen_di: set[tuple[str, str, str]] = set()
    seen_df: set[tuple[str, str, str, str]] = set()
    seen_dfl: set[tuple[str, str]] = set()
    seen_dmg: set[tuple[str, int]] = set()
    for row, loc in zip(parsed.pop("deleted_row_move", ()), row_locs_by_table.pop("deleted_row_move", ()), strict=True):
        seq, duid = _del_seq_of("deleted_row_move", row.get("seq"), loc, refuse), str(row["deleted_row_uid"])
        if seq is not None and check_del_child("deleted_row_move", duid, loc, seen_dm, (duid, seq)):
            del_moves.setdefault(duid, []).append((seq, str(row["move_name"])))
    for row, loc in zip(parsed.pop("deleted_row_item", ()), row_locs_by_table.pop("deleted_row_item", ()), strict=True):
        duid, tbl, ikey = str(row["deleted_row_uid"]), str(row["tbl"]), str(row["item_key"])
        if tbl != "__meta__" and tbl not in TABLE_SPECS:
            refuse(f"{_loc_str(loc, 'deleted_row_item')}: unknown table in deletion")
            continue
        if tbl != "__meta__" and not _valid_deleted_item_key(tbl, ikey):
            refuse(f"{_loc_str(loc, 'deleted_row_item')}: invalid item_key")
            continue
        if check_del_child("deleted_row_item", duid, loc, seen_di, (duid, tbl, ikey), lambda t=tbl, k=ikey, u=row.get("item_uid"): _del_item_live(t, k, u, get_live), f"incomplete deletion item beside live row ({ikey}); {_MERGE_HINT}"):
            del_items.setdefault(duid, []).append(row)
            item_locs[(duid, tbl, ikey)] = loc
    for row, loc in zip(parsed.pop("deleted_row_field", ()), row_locs_by_table.pop("deleted_row_field", ()), strict=True):
        duid, tbl, ikey, field = str(row["deleted_row_uid"]), str(row["tbl"]), str(row["item_key"]), str(row["field"])
        if tbl not in TABLE_SPECS:
            refuse(f"{_loc_str(loc, 'deleted_row_field')}: unknown table in deletion")
            continue
        if not _valid_deleted_item_key(tbl, ikey):
            refuse(f"{_loc_str(loc, 'deleted_row_field')}: invalid item_key")
            continue
        try:
            decoded = _decode_scalar(str(row["val_type"]), row["val_text"], row["val_int"], row["val_real"])
        except (ValueError, TypeError, RecursionError):
            refuse(f"{_loc_str(loc, 'deleted_row_field')}: invalid value")
            continue
        if check_del_child("deleted_row_field", duid, loc, seen_df, (duid, tbl, ikey, field), lambda t=tbl, k=ikey: (t, k) in get_live()[1], f"incomplete deletion field beside live row ({ikey}); {_MERGE_HINT}"):
            del_fields.setdefault((duid, tbl, ikey), {})[field] = decoded
            field_locs.setdefault((duid, tbl, ikey), loc)
    for row, loc in zip(parsed.pop("deleted_row_filled", ()), row_locs_by_table.pop("deleted_row_filled", ()), strict=True):
        duid, gap_key = str(row["deleted_row_uid"]), str(row["gap_key"])
        if check_del_child("deleted_row_filled", duid, loc, seen_dfl, (duid, gap_key)):
            del_filled.setdefault(duid, {})[gap_key] = str(row["filled_by"])
    for row, loc in zip(parsed.pop("deleted_row_migration", ()), row_locs_by_table.pop("deleted_row_migration", ()), strict=True):
        seq, duid = _del_seq_of("deleted_row_migration", row.get("seq"), loc, refuse), str(row["deleted_row_uid"])
        if seq is not None and check_del_child("deleted_row_migration", duid, loc, seen_dmg, (duid, seq)):
            del_migs.setdefault(duid, []).append((seq, str(row["migration"])))
    for fkey, floc in field_locs.items():
        if fkey not in item_locs:
            _, tbl, ikey = fkey
            _handle_del_orphan(
                "deleted_row_field", floc, is_live=(tbl, ikey) in get_live()[1],
                msg_live=f"incomplete deletion field beside live row ({ikey}); {_MERGE_HINT}",
                msg_lost=f"orphan field for missing deleted_row_item ({ikey}); {_MERGE_HINT}",
                errors=errors, refuse=refuse,
            )
    return del_moves, del_items, del_fields, del_filled, del_migs, item_locs, del_detail_locs


def _assemble_deleted_row(tbl: str, raw_fields: Mapping[str, Any]) -> dict[str, Any]:
    rdict: dict[str, Any] = {}
    nested: dict[str, dict[str, Any]] = {}
    for fname, fval in raw_fields.items():
        matched = False
        for prefix, col in _DEL_PREFIX_TO_COL:
            if fname.startswith(prefix):
                nested.setdefault(col, {})[fname[len(prefix):]] = fval
                matched = True
                break
        if not matched:
            rdict[fname] = fval
    if tbl == "node":
        rdict["attrs_json"] = canonical_json({**_parse_obj(rdict.get("attrs_json")), **nested.get("attrs_json", {})})
    elif tbl == "edge":
        merged_e = {**_parse_obj(rdict.get("attrs_json")), **nested.get("attrs_json", {})}
        if merged_e or "attrs_json" in rdict:
            rdict["attrs_json"] = canonical_json(merged_e)
    elif tbl in ("evidence", "chunk"):
        rdict["locator_json"] = canonical_json({**_parse_obj(rdict.get("locator_json")), **nested.get("locator_json", {})})
        rdict["anchor_json"] = canonical_json({**_parse_obj(rdict.get("anchor_json")), **nested.get("anchor_json", {})})
    elif tbl == "source":
        rdict["settings_json"] = canonical_json({**_parse_obj(rdict.get("settings_json")), **nested.get("settings_json", {})})
    return rdict


def _rehydrate_deletions(
    parsed: dict[str, list[dict[str, Any]]],
    row_uids_by_table: Mapping[str, list[str | None]],
    row_locs_by_table: dict[str, list[tuple[str, int]]],
    row_shas_by_table: Mapping[str, list[str | None]],
    *,
    apart: bool,
    forget: bool,
    kb_dir: Path | None,
    errors: list[str],
    refuse: Any,
    sink: _TornSink,
) -> None:
    if not any(parsed.get(t) for t in _DEL_TABLES):
        for t in _DEL_TABLES[1:]:
            parsed.pop(t, None)
            row_locs_by_table.pop(t, None)
        return
    cached_live: list[tuple[set[tuple[str, str]], set[tuple[str, str]]]] = []

    def get_live() -> tuple[set[tuple[str, str]], set[tuple[str, str]]]:
        if not cached_live:
            cached_live.append(_live_row_sets(parsed, row_uids_by_table))
        return cached_live[0]

    del_rows = parsed.get("deleted_row", ())
    del_parents = {str(r[UID]) for r in del_rows if r.get(UID) is not None}
    del_moves, del_items, del_fields, del_filled, del_migs, item_locs, del_detail_locs = _rehydrate_del_children(
        parsed, row_locs_by_table, del_parents, get_live, errors, refuse,
    )
    for row in del_rows:
        if row.get(UID) is not None:
            row["moves"] = canonical_json([mv for _, mv in sorted(del_moves.get(str(row[UID]), ()))])
    purged_keys, moves = _purged_row_keys(del_rows, kb_dir)
    del_shas = row_shas_by_table.get("deleted_row", ())
    for idx, (row, loc) in enumerate(zip(del_rows, row_locs_by_table.get("deleted_row", ()), strict=True)):
        duid = str(row[UID]) if row.get(UID) is not None else ""
        if not duid:
            refuse(f"{_loc_str(loc, 'deleted_row')}: deleted_row row missing {UID}")
        row["moves"] = canonical_json([mv for _, mv in sorted(del_moves.get(duid, ()))])
        content = Content()
        is_purged = _has_purge_mark(row, purged_keys, moves)
        for item in del_items.get(duid, ()):
            tbl, ikey = str(item["tbl"]), str(item["item_key"])
            raw_fields = del_fields.get((duid, tbl, ikey)) if tbl != "__meta__" else None
            if tbl != "__meta__" and not raw_fields:
                if item.get("item_uid") is not None and not is_purged:
                    iloc = item_locs.get((duid, tbl, ikey), loc)
                    is_live = (tbl, str(item["item_uid"])) in get_live()[0]
                    dkey = f"deleted_row:{row.get('row_key', '?')}"
                    rkey, hint = sink.hint("deleted_row", dkey, duid)
                    msg_lost = f"deleted_row_item without fields ({ikey}); {hint}"
                    _handle_del_orphan(
                        "deleted_row_item", iloc, is_live=is_live,
                        msg_live=f"deleted_row_item without fields beside live row ({ikey}); {hint}",
                        msg_lost=msg_lost,
                        errors=errors, refuse=refuse,
                    )
                    if not is_live:
                        sink.record("deleted_row", rkey or dkey, duid, f"{_loc_str(iloc, 'deleted_row_item')}: {msg_lost}")
                    continue
            if item.get("created_at") is not None or item.get("updated_at") is not None:
                content.times[ikey] = (item.get("created_at"), item.get("updated_at"))
            if item.get("written_by") is not None or item.get("reviewed_by") is not None:
                content.who[ikey] = (str(item.get("written_by") or ""), str(item.get("reviewed_by") or ""))
            if tbl == "__meta__" or not raw_fields:
                continue
            rdict = _assemble_deleted_row(tbl, raw_fields)
            content.rows.setdefault(tbl, []).append(rdict)
            if item.get("item_uid") is not None:
                if tbl in ("evidence", "review"):
                    cnt_key = str(rdict["seq" if tbl == "evidence" else "round"])
                    content.uids.setdefault(str(rdict["row_key"]), {}).setdefault(tbl, {})[cnt_key] = str(item["item_uid"])
                else:
                    content.uids.setdefault(ikey, {})["row"] = str(item["item_uid"])
        content.filled = del_filled.get(duid, {})
        content.applied = [m for _, m in sorted(del_migs.get(duid, ()))]
        row["content"] = content.to_json() if (content or content.applied or content.times or content.who) else None
        sha_ok = True
        if not apart and idx < len(del_shas):
            live_now = _deleted_parent_is_live(row, get_live)
            sha_ok = _check_one_deleted_sha(row, duid, loc, del_shas[idx], del_detail_locs.get(duid, ()), is_purged, live_now, errors, refuse, sink)
        if not (apart or forget) and sha_ok and not is_purged and (problem := deleted.line_problem(row)):
            refuse(f"{_loc_str(loc, 'deleted_row')}: {problem}")
        if apart or forget:
            row.pop(UID, None)


def _deleted_parent_is_live(row: Mapping[str, Any], get_live: Any) -> bool:
    rk = str(row.get("row_key") or "")
    try:
        tbl, _ = parse_row_key(rk)
    except ValueError:
        return False
    lu, lk = get_live()
    ruid = row.get("row_uid")
    return (ruid is not None and (tbl, str(ruid)) in lu) or (tbl, rk) in lk


_DIGEST_ERR = object()


def _sample_detail_locs(dlocs_raw: Sequence[tuple[str, int]], limit: int = 3) -> tuple[str, str]:
    unique = list(dict.fromkeys(dlocs_raw))
    first_per_file: list[tuple[str, int]] = []
    rest: list[tuple[str, int]] = []
    seen_files: set[str] = set()
    for dl in unique:
        if dl[0] not in seen_files:
            seen_files.add(dl[0])
            first_per_file.append(dl)
        else:
            rest.append(dl)
    ordered = first_per_file + rest
    shown = ", ".join(_loc_str(dl, "") for dl in ordered[:limit])
    more = f" (+{len(ordered) - limit} more)" if len(ordered) > limit else ""
    return shown, more


def _check_one_deleted_sha(
    row: Mapping[str, Any],
    duid: str,
    core_loc: tuple[str, int],
    expected: str | None,
    dlocs_raw: Sequence[tuple[str, int]],
    is_purged: bool,
    is_live: bool,
    errors: list[str],
    refuse: Any,
    sink: _TornSink,
) -> bool:
    if is_purged:
        return True
    try:
        actual: Any = detail_digest("deleted_row", row)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        actual = _DIGEST_ERR
    if actual == expected:
        return True
    core_place = _loc_str(core_loc, "deleted_row")
    pkey = f"deleted_row:{row.get('row_key', '?')}"
    rkey, hint = sink.hint("deleted_row", pkey, duid)
    if dlocs_raw:
        shown, more = _sample_detail_locs(dlocs_raw)
        msg = f"{core_place}: {pkey} (deleted_row {UID} {duid}): {DETAIL_SHA} does not match details at {shown}{more}; {hint}"
    else:
        msg = f"{core_place}: {pkey} (deleted_row {UID} {duid}): {DETAIL_SHA} does not match missing detail row; {hint}"
    sink.record("deleted_row", rkey or pkey, duid, msg)
    if is_live:
        errors.append(msg)
    else:
        refuse(msg)
    return False


def _check_detail_shas(
    parsed: Mapping[str, list[dict[str, Any]]],
    row_uids_by_table: Mapping[str, list[str | None]],
    row_locs_by_table: Mapping[str, list[tuple[str, int]]],
    row_shas_by_table: Mapping[str, list[str | None]],
    detail_locs: Mapping[tuple[str, str], list[tuple[str, int]]],
    active_by_uid: Mapping[tuple[str, str], dict[str, Any]],
    owners: _Owners | None,
    refuse: Any,
    sink: _TornSink,
) -> None:
    for table in ("source", "node", "edge", "evidence", "chunk"):
        rows = parsed.get(table, ())
        uids_t = row_uids_by_table.get(table, ())
        locs_t = row_locs_by_table.get(table, ())
        shas_t = row_shas_by_table.get(table, ())
        for row, row_uid, core_loc, expected in zip(rows, uids_t, locs_t, shas_t, strict=True):
            if row_uid is None or (table, row_uid) in active_by_uid or (owners is not None and owners.find(table, row) is not None):
                continue
            actual = detail_digest(table, row)
            if actual == expected:
                continue
            core_place = _loc_str(core_loc, table)
            pkey = _safe_row_key(table, row, row_uid)
            rkey, hint = sink.hint(table, pkey, row_uid)
            dlocs_raw = detail_locs.get((table, row_uid), ())
            if dlocs_raw:
                shown, more = _sample_detail_locs(dlocs_raw)
                msg = f"{core_place}: {pkey} ({table} {UID} {row_uid}): {DETAIL_SHA} does not match details at {shown}{more}; {hint}"
            else:
                msg = f"{core_place}: {pkey} ({table} {UID} {row_uid}): {DETAIL_SHA} does not match missing detail row; {hint}"
            sink.record(table, rkey or pkey, row_uid, msg)
            refuse(msg)


def _check_cross_part_duplicates(
    parsed: Mapping[str, list[dict[str, Any]]],
    uid_map: Mapping[str, list[int]],
    row_locs_by_table: Mapping[str, list[tuple[str, int]]],
    refuse: Any,
) -> None:
    for tbl in TABLE_SPECS:
        locs = row_locs_by_table.get(tbl, ())
        if len({fname for fname, _ in locs}) <= 1:
            continue
        rows = parsed.get(tbl, ())
        has_uids = tbl in uid_map and len(uid_map[tbl]) == len(rows)
        uids_t = uid_map[tbl] if has_uids else [0] * len(rows)
        seen_pk: dict[tuple[Any, ...], tuple[str, int]] = {}
        seen_uid: dict[int, tuple[str, int]] = {}
        for row, uid_val, (fname, lineno) in zip(rows, uids_t, locs, strict=True):
            pk = row_pk_tuple(tbl, row)
            if pk in seen_pk and seen_pk[pk][0] != fname:
                prev_f, prev_l = seen_pk[pk]
                refuse(f"{path_of(prev_f)}:{prev_l} and {path_of(fname)}:{lineno}: duplicate {tbl} row {repr('|'.join(map(str, pk)))} across table parts; {_MERGE_HINT}")
            else:
                seen_pk.setdefault(pk, (fname, lineno))
            if has_uids and uid_val in seen_uid and seen_uid[uid_val][0] != fname:
                prev_f, prev_l = seen_uid[uid_val]
                refuse(f"{path_of(prev_f)}:{prev_l} and {path_of(fname)}:{lineno}: duplicate {tbl} {UID} {tsid.to_text(uid_val)} across table parts; {_MERGE_HINT}")
            elif has_uids:
                seen_uid.setdefault(uid_val, (fname, lineno))


def _settle_table_files(
    tbl: str,
    parsed: dict[str, list[dict[str, Any]]],
    uid_map: dict[str, list[int]],
    row_locs_by_table: Mapping[str, list[tuple[str, int]]],
    dirty_names: set[str],
    has_uids: bool,
) -> None:
    locs = row_locs_by_table.get(tbl, ())
    rows = parsed[tbl]
    uids_t = uid_map[tbl] if has_uids else [0] * len(rows)
    by_file: dict[str, tuple[list[dict[str, Any]], list[int]]] = {}
    for row, uid_val, (fname, _lineno) in zip(rows, uids_t, locs, strict=True):
        bucket = by_file.setdefault(fname, ([], []))
        bucket[0].append(row)
        bucket[1].append(uid_val)
    out_rows: list[dict[str, Any]] = []
    out_uids: list[int] = []
    for fname, (part_rows, part_uids) in by_file.items():
        if fname in dirty_names:
            if has_uids:
                part_rows, part_uids = settle_lines(tbl, part_rows, part_uids, fname)
            else:
                part_rows = each_once(tbl, part_rows, fname)
        out_rows.extend(part_rows)
        if has_uids:
            out_uids.extend(part_uids)
    parsed[tbl] = out_rows
    if has_uids:
        uid_map[tbl] = out_uids


def parse_files(
    files: Mapping[str, bytes],
    *,
    strict: bool = True,
    apart: bool = False,
    forget: bool = False,
    uids: dict[str, list[int]] | None = None,
    kb_dir: Path | None = None,
    torn: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    """Parses normalized `sqldump-6` files back into hydrated row dicts and optional `uids`."""
    errors: list[str] = []
    sink = _TornSink(kb_dir if not apart else None, torn)

    def refuse(msg: str, cause: ValueError | None = None) -> None:
        if strict:
            raise DumpFormatError(msg) from cause
        errors.append(msg)

    parsed, uid_map, row_uids_by_table, row_shas_by_table, row_locs_by_table, unsorted_files = _parse_raw_tables(
        files, strict=strict, apart=apart, forget=forget, uids=uids, refuse=refuse, errors=errors,
    )
    if not apart:
        _check_detail_order(parsed, row_uids_by_table, row_locs_by_table, errors)
    _rehydrate_deletions(
        parsed, row_uids_by_table, row_locs_by_table, row_shas_by_table,
        apart=apart, forget=forget, kb_dir=kb_dir, errors=errors, refuse=refuse, sink=sink,
    )
    active_by_uid, active_keys = _active_deleted(parsed.get("deleted_row", ()), kb_dir)
    parent_sets = {t: {u for u in row_uids_by_table.get(t, ()) if u is not None} for t in ("source", "node", "edge", "evidence", "chunk")}
    parent_info = _build_parent_info(parsed, row_uids_by_table, row_locs_by_table)
    detail_locs: dict[tuple[str, str], list[tuple[str, int]]] = {}

    _rehydrate_sources(
        parsed, row_uids_by_table, row_locs_by_table, parent_sets, parent_info,
        active_by_uid, uid_map, uids, apart, forget, refuse, sink, detail_locs, row_shas_by_table,
    )
    _rehydrate_subtype_table(
        parsed, row_uids_by_table, row_locs_by_table,
        parent_tbl="node", fk_col="node_uid", extra_tbl="node_attr_extra",
        is_sub=is_node_subtype, always_set=True, parent_sets=parent_sets, parent_info=parent_info,
        active_by_uid=active_by_uid, uid_map=uid_map, uids=uids, apart=apart, forget=forget, refuse=refuse,
        sink=sink, detail_locs=detail_locs, row_shas_by_table=row_shas_by_table,
    )
    _rehydrate_subtype_table(
        parsed, row_uids_by_table, row_locs_by_table,
        parent_tbl="edge", fk_col="edge_uid", extra_tbl="edge_attr_extra",
        is_sub=is_edge_subtype, always_set=False, parent_sets=parent_sets, parent_info=parent_info,
        active_by_uid=active_by_uid, uid_map=uid_map, uids=uids, apart=apart, forget=forget, refuse=refuse,
        sink=sink, detail_locs=detail_locs, row_shas_by_table=row_shas_by_table,
    )
    owners = _Owners(parsed.get("node", ()), active_keys) if active_keys else None
    for parent_tbl in ("evidence", "chunk"):
        _rehydrate_locator_anchor(
            parsed, row_uids_by_table, row_locs_by_table,
            parent_tbl=parent_tbl, parent_sets=parent_sets, parent_info=parent_info,
            active_by_uid=active_by_uid, owners=owners, uid_map=uid_map, uids=uids, apart=apart, forget=forget,
            refuse=refuse, sink=sink, detail_locs=detail_locs, row_shas_by_table=row_shas_by_table,
        )
    if strict and not apart:
        _check_cross_part_duplicates(parsed, uid_map, row_locs_by_table, refuse)
    if not apart:
        _check_detail_shas(parsed, row_uids_by_table, row_locs_by_table, row_shas_by_table, detail_locs, active_by_uid, owners, refuse, sink)
    if strict and not apart:
        for tbl in sorted(unsorted_files):
            if tbl in parsed:
                try:
                    has_uids = uids is not None and tbl in uid_map and len(uid_map[tbl]) == len(parsed[tbl])
                    _settle_table_files(tbl, parsed, uid_map, row_locs_by_table, unsorted_files[tbl], has_uids)
                except ValueError as exc:
                    raise DumpFormatError(str(exc)) from exc
    if uids is not None and not (apart or forget):
        uids.update(uid_map)
    if strict and uids is not None and not apart:
        errors += drop_old_places(parsed, uids) + one_row_each(parsed, uids)
    if not any(rows for tbl, rows in parsed.items() if tbl not in SIDE_SPECS):
        errors.append("empty input")
    return parsed, errors
