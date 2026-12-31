"""Normalized child-table codecs for structured node attributes in `sqldump-6` (pure domain, zero I/O, zero regexes)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from gungye_wiki.domain.model import canonical_json

SOURCE_INDEX_LISTS: tuple[str, ...] = ("analyzers", "coverage", "inputs", "methods", "unaccounted")
SOURCE_INDEX_LIST_SET: frozenset[str] = frozenset(SOURCE_INDEX_LISTS)

CHILD_ATTR_FIELDS: dict[str, frozenset[str]] = {
    "function": frozenset({"signature"}),
    "gap": frozenset({"candidates"}),
    "table": frozenset({"indexes"}),
    "source_index": SOURCE_INDEX_LIST_SET,
}

_SIG_KEYS = frozenset({"params", "returns", "overloads"})
_PARAM_KEYS = frozenset({"name", "type", "optional", "keywords", "variadic"})
_PARAM_FLAGS = ("optional", "keywords", "variadic")
_MAX_OVERLOADS = 1000

SigRow = tuple[int, str | None]  # (n, returns)
ParamRow = tuple[int, int, str, str | None, int, int, int]  # (n, seq, name, type, optional, keywords, variadic)
TableKeyRow = tuple[int, str, str]  # (seq, kind, name)
TableKeyColRow = tuple[int, int, str]  # (key_seq, seq, column)
SourceIndexEntryRow = tuple[str, int, str, str]  # (list, seq, name, value)


def _check_sig_param(raw: Any, seq: int) -> ParamRow:
    if not isinstance(raw, dict):
        raise ValueError(f"function signature param[{seq}] must be a JSON object")
    extra = sorted(set(raw) - _PARAM_KEYS)
    if extra:
        raise ValueError(f"function signature param has unsupported key(s): {', '.join(extra)}")
    name = raw.get("name")
    if not isinstance(name, str) or not name:
        raise ValueError(f"function signature param[{seq}] requires a non-empty string 'name'")
    kind = raw.get("type")
    if "type" in raw and (not isinstance(kind, str) or not kind):
        raise ValueError(f"function signature param[{seq}] 'type' must be a non-empty string")
    flags: list[int] = []
    for flag in _PARAM_FLAGS:
        if flag in raw:
            if raw[flag] is not True:
                raise ValueError(f"function signature param[{seq}] '{flag}' must be true when present")
            flags.append(1)
        else:
            flags.append(0)
    return (0, seq, name, kind, flags[0], flags[1], flags[2])


def encode_signature(raw: Any) -> tuple[list[SigRow], list[ParamRow]]:
    """Validates and splits `node_function.signature` into `(signatures, params)`.

    `n = 0` holds the primary signature (`returns` + `params`); `n = 1..overloads` hold overload markers.
    Any unsupported key or shape raises `ValueError` instead of dropping data.
    """
    if not isinstance(raw, str) or not raw:
        raise ValueError("function signature must be a non-empty JSON object string")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("function signature must be a JSON object")
    extra = sorted(set(data) - _SIG_KEYS)
    if extra:
        raise ValueError(f"function signature has unsupported key(s): {', '.join(extra)}")
    raw_params = data.get("params")
    if not isinstance(raw_params, list):
        raise ValueError("function signature requires a 'params' list")
    returns = data.get("returns")
    if "returns" in data and (not isinstance(returns, str) or not returns):
        raise ValueError("function signature 'returns' must be a non-empty string")
    overloads = 0
    if "overloads" in data:
        ov = data["overloads"]
        if isinstance(ov, bool) or not isinstance(ov, int) or ov < 1 or ov > _MAX_OVERLOADS:
            raise ValueError(f"function signature 'overloads' must be an integer between 1 and {_MAX_OVERLOADS}")
        overloads = ov
    sigs: list[SigRow] = [(0, returns)]
    for idx in range(1, overloads + 1):
        sigs.append((idx, None))
    params = [_check_sig_param(item, seq) for seq, item in enumerate(raw_params)]
    return sigs, params


def decode_signature(sigs: Sequence[SigRow], params: Sequence[ParamRow]) -> str:
    """Rebuilds canonical `node_function.signature` JSON from normalized child rows."""
    by_n = {int(n): ret for n, ret in sigs}
    if 0 not in by_n:
        raise ValueError("node_function_signature missing primary row n=0")
    out_params: list[dict[str, Any]] = []
    for n, seq, name, kind, opt, kw, var in sorted(params, key=lambda r: (int(r[0]), int(r[1]))):
        if int(n) != 0:
            raise ValueError(f"node_function_param has unexpected signature n={n}")
        item: dict[str, Any] = {"name": str(name)}
        if kind is not None:
            item["type"] = str(kind)
        if int(opt):
            item["optional"] = True
        if int(kw):
            item["keywords"] = True
        if int(var):
            item["variadic"] = True
        out_params.append(item)
    payload: dict[str, Any] = {"params": out_params}
    if by_n[0] is not None:
        payload["returns"] = str(by_n[0])
    overloads = sum(1 for n in by_n if n >= 1)
    if overloads:
        payload["overloads"] = overloads
    return canonical_json(payload)


def encode_gap_candidates(raw: Any) -> list[tuple[int, str]]:
    """Validates and splits `node_gap.candidates` JSON list into `[(seq, candidate), ...]`."""
    if not isinstance(raw, str) or not raw:
        raise ValueError("gap candidates must be a non-empty JSON list of strings")
    data = json.loads(raw)
    if not isinstance(data, list) or not data:
        raise ValueError("gap candidates must be a non-empty JSON list of strings")
    out: list[tuple[int, str]] = []
    for seq, item in enumerate(data):
        if not isinstance(item, str):
            raise ValueError(f"gap candidates[{seq}] must be a string")
        out.append((seq, item))
    return out


def decode_gap_candidates(rows: Sequence[tuple[int, str]]) -> str:
    """Rebuilds canonical `node_gap.candidates` JSON list from normalized rows."""
    return canonical_json([str(cand) for _, cand in sorted(rows, key=lambda r: int(r[0]))])


def decode_table_indexes(keys: Sequence[TableKeyRow], cols: Sequence[TableKeyColRow]) -> str:
    """Rebuilds `node_table.indexes` text from normalized `(keys, cols)` rows (preserving raw fallbacks)."""
    ordered_keys = sorted(keys, key=lambda r: int(r[0]))
    cols_by_key: dict[int, list[str]] = {}
    for kseq, cseq, cname in sorted(cols, key=lambda r: (int(r[0]), int(r[1]))):
        cols_by_key.setdefault(int(kseq), []).append(str(cname))
    valid_keys = {int(k[0]) for k in ordered_keys}
    if extra := sorted(cols_by_key.keys() - valid_keys):
        raise ValueError(f"node_table_key_column orphan key_seq={extra[0]}")
    if len(ordered_keys) == 1 and str(ordered_keys[0][1]) == "raw" and not cols:
        return str(ordered_keys[0][2])
    parts: list[str] = []
    for kseq, kind, name in ordered_keys:
        if int(kseq) not in cols_by_key:
            raise ValueError(f"node_table_key seq={kseq} has no columns")
        head = f"{kind} {name}" if name else str(kind)
        parts.append(f"{head}({','.join(cols_by_key[int(kseq)])})")
    return "; ".join(parts)


def encode_table_indexes(raw: Any) -> tuple[list[TableKeyRow], list[TableKeyColRow]]:
    """Splits `node_table.indexes` into `(keys, cols)`; non-fitting legacy text is kept in one `kind='raw'` row."""
    if not isinstance(raw, str):
        raise ValueError("table indexes must be a string")
    text = raw
    if not text:
        return [(0, "raw", "")], []
    keys: list[TableKeyRow] = []
    cols: list[TableKeyColRow] = []
    for seq, part in enumerate(text.split("; ")):
        open_at = part.find("(")
        if open_at <= 0 or not part.endswith(")"):
            return [(0, "raw", text)], []
        head, body = part[:open_at], part[open_at + 1:-1]
        if not body:
            return [(0, "raw", text)], []
        kind, sep, name = head.partition(" ")
        if not kind or kind == "raw" or (sep and not name) or "(" in name or ")" in name or " " in name:
            return [(0, "raw", text)], []
        cnames = body.split(",")
        if any(not c for c in cnames):
            return [(0, "raw", text)], []
        keys.append((seq, kind, name))
        cols.extend((seq, cseq, cname) for cseq, cname in enumerate(cnames))
    if decode_table_indexes(keys, cols) != text:
        return [(0, "raw", text)], []
    return keys, cols


def encode_source_index_list(list_name: str, raw: Any) -> list[SourceIndexEntryRow]:
    """Splits one `node_source_index` list field into `(list, seq, name, value)`; legacy text uses `(list, 0, '', raw)`."""
    if list_name not in SOURCE_INDEX_LIST_SET:
        raise ValueError(f"unknown source_index list: {list_name!r}")
    if not isinstance(raw, str):
        raise ValueError(f"source_index.{list_name} must be a string")
    if not raw:
        return [(list_name, 0, "", "")]
    if list_name == "unaccounted":
        try:
            obj = json.loads(raw)
        except ValueError:
            return [(list_name, 0, "", raw)]
        if (
            isinstance(obj, dict)
            and obj
            and all(isinstance(k, str) and k and isinstance(v, int) and not isinstance(v, bool) for k, v in obj.items())
            and canonical_json(obj) == raw
        ):
            return [(list_name, seq, k, str(v)) for seq, (k, v) in enumerate(sorted(obj.items()))]
        return [(list_name, 0, "", raw)]
    sep = "@" if list_name == "analyzers" else "="
    pairs: list[tuple[str, str]] = []
    for tok in raw.split():
        name, found, val = tok.partition(sep)
        if not found or not name:
            return [(list_name, 0, "", raw)]
        pairs.append((name, val))
    if not pairs or " ".join(f"{n}{sep}{v}" for n, v in pairs) != raw:
        return [(list_name, 0, "", raw)]
    return [(list_name, seq, n, v) for seq, (n, v) in enumerate(pairs)]


def decode_source_index_list(list_name: str, entries: Sequence[tuple[int, str, str]]) -> str:
    """Rebuilds one `node_source_index` list field from normalized `(seq, name, value)` rows."""
    ordered = sorted(entries, key=lambda r: int(r[0]))
    if len(ordered) == 1 and str(ordered[0][1]) == "":
        return str(ordered[0][2])
    if list_name == "unaccounted":
        return canonical_json({str(name): int(val) for _, name, val in ordered})
    sep = "@" if list_name == "analyzers" else "="
    return " ".join(f"{name}{sep}{val}" for _, name, val in ordered)


def is_child_attr(node_type: str, field_name: str, field_type: str = "text") -> bool:
    return field_type == "text" and field_name in CHILD_ATTR_FIELDS.get(node_type, ())


def node_child_fields(node_type: str, attrs: Mapping[str, Any]) -> dict[str, Any]:
    """Returns subset of `attrs` belonging to normalized child tables for `node_type`."""
    wanted = CHILD_ATTR_FIELDS.get(node_type)
    if not wanted:
        return {}
    return {k: v for k, v in attrs.items() if k in wanted and v is not None}
