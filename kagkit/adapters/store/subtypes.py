"""Class Table Inheritance (node_<type>, edge_<rel>) and normalized child tables for kb.db (zero JSON columns)."""

from __future__ import annotations

import functools
import hashlib
import json
import sqlite3
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any

import peewee as pw

from dataclasses import dataclass

from kagkit.adapters.store.opened import CHUNK_SIZE, chunk_limit, pad_in_bucket
from kagkit.domain.model import canonical_json
from kagkit.domain.pack_schema import FieldSpec, Pack
from kagkit.domain.sqldump6_child_attrs import (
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
    is_child_attr,
)
from kagkit.domain.sqldump6_names import quote_ident, subtype_slug
from kagkit.domain.validator import too_large

_RESERVED_NODE_COLS = frozenset({"node_uid", "node_id"})
_RESERVED_EDGE_COLS = frozenset({"edge_uid", "src", "dst"})
_REFUSES = (sqlite3.IntegrityError, OverflowError, UnicodeEncodeError)


def _is_iso_date(val: str) -> bool:
    if len(val) != 10 or val[4] != "-" or val[7] != "-":
        return False
    digits = val[:4] + val[5:7] + val[8:]
    return digits.isascii() and digits.isdigit()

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
_LOC_TYPES = dict(LOCATOR_COLS)
_ANC_TYPES = dict(ANCHOR_COLS)
_DETAIL_TABLES = frozenset({"source", "node", "edge", "evidence", "chunk"})


def quote_literal(value: str) -> str:
    """Quotes a SQLite single-quoted string literal safely."""
    if "\x00" in value:
        raise ValueError(f"literal contains NUL byte: {value!r}")
    return "'" + value.replace("'", "''") + "'"


def node_subtype_table(tkey: str) -> str:
    return f"{subtype_slug('node', tkey)}_row"


def node_subtype_view(tkey: str) -> str:
    return subtype_slug("node", tkey)


def edge_subtype_table(rkey: str) -> str:
    return f"{subtype_slug('edge', rkey)}_row"


def edge_subtype_view(rkey: str) -> str:
    return subtype_slug("edge", rkey)


def attr_column_map(
    fields_map: Mapping[str, FieldSpec],
    reserved: frozenset[str],
) -> tuple[tuple[str, str, FieldSpec], ...]:
    """Deterministically maps `(logical_field_name, physical_col_name, FieldSpec)`.

    Preserves safe names (including names containing `"`, quoted everywhere via `quote_ident`).
    Names that collide case-insensitively (e.g. `Order` and `order`), clash with reserved FK/view
    columns, start with `attr_h_`, contain NUL, or exceed 64 chars get `attr_h_<12hex>`.
    """
    used_lower: set[str] = set(reserved)
    out: list[tuple[str, str, FieldSpec]] = []
    for fname in sorted(fields_map):
        fspec = fields_map[fname]
        lower = fname.lower()
        if (
            "\x00" not in fname
            and len(fname) <= 64
            and lower not in used_lower
            and not lower.startswith("attr_h_")
        ):
            col_name = fname
        else:
            col_name = f"attr_h_{hashlib.sha256(fname.encode('utf-8')).hexdigest()[:12]}"
            if col_name.lower() in used_lower:
                raise ValueError(f"attribute column collision for {fname!r} -> {col_name!r}")
        used_lower.add(col_name.lower())
        out.append((fname, col_name, fspec))
    return tuple(out)


class _AnyField(pw.Field):
    """SQLite STRICT `ANY` column so integer `1` is not coerced to float `1.0`."""

    field_type = "ANY"


def _field_for_spec(col_name: str, fspec: FieldSpec) -> pw.Field:
    qid = quote_ident(col_name)
    if fspec.field_type == "int":
        return pw.IntegerField(column_name=col_name, null=False) if fspec.required else pw.IntegerField(column_name=col_name, null=True)
    if fspec.field_type == "float":
        num_checks: list[pw.Node] = [pw.Check(f"({qid} IS NULL OR typeof({qid}) IN ('integer', 'real'))")]
        return (
            _AnyField(column_name=col_name, null=False, constraints=num_checks)
            if fspec.required
            else _AnyField(column_name=col_name, null=True, constraints=num_checks)
        )
    if fspec.field_type == "bool":
        checks: list[pw.Node] = [pw.Check(f"{qid} IN (0, 1)")]
        return (
            pw.IntegerField(column_name=col_name, null=False, constraints=checks)
            if fspec.required
            else pw.IntegerField(column_name=col_name, null=True, constraints=checks)
        )
    if fspec.field_type == "date":
        date_checks: list[pw.Node] = [
            pw.Check(f"{qid} GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND instr({qid}, char(0)) = 0")
        ]
        return (
            pw.TextField(column_name=col_name, null=False, constraints=date_checks)
            if fspec.required
            else pw.TextField(column_name=col_name, null=True, constraints=date_checks)
        )
    return pw.TextField(column_name=col_name, null=False) if fspec.required else pw.TextField(column_name=col_name, null=True)


def _subtype_model(
    table_name: str,
    fk_target: type[pw.Model],
    fk_col: str,
    fields_map: Mapping[str, FieldSpec],
    reserved_cols: frozenset[str],
) -> tuple[type[pw.Model], tuple[tuple[str, str, FieldSpec], ...]]:
    ordered = attr_column_map(fields_map, reserved_cols)
    attrs: dict[str, Any] = {
        fk_col: pw.ForeignKeyField(fk_target, column_name=fk_col, primary_key=True, on_delete="CASCADE", backref="+"),
    }
    for idx, (_fname, col_name, fspec) in enumerate(ordered):
        attrs[f"f_{idx}"] = _field_for_spec(col_name, fspec)
    meta = type("Meta", (), {"table_name": table_name, "legacy_table_names": False, "strict_tables": True})
    attrs["Meta"] = meta
    return type(table_name, (pw.Model,), attrs), ordered


def _check_no_collision(kind: str, keys: Sequence[str], table_fn: Any) -> None:
    seen: dict[str, str] = {}
    for key in keys:
        tbl = table_fn(key)
        lk = tbl.lower()
        if lk in seen:
            raise ValueError(f"{kind} subtype table collision: {seen[lk]!r} and {key!r} -> {tbl!r}")
        seen[lk] = key


@functools.lru_cache(maxsize=64)
def _cached_node_models(
    fingerprint: str,
    all_keys: tuple[str, ...],
    items: tuple[tuple[str, tuple[tuple[str, FieldSpec], ...]], ...],
) -> dict[str, tuple[type[pw.Model], tuple[tuple[str, str, FieldSpec], ...]]]:
    from kagkit.adapters.store.models import MODELS

    _check_no_collision("node", all_keys, node_subtype_table)
    out: dict[str, tuple[type[pw.Model], tuple[tuple[str, str, FieldSpec], ...]]] = {}
    for tkey, ordered in items:
        if ordered:
            out[tkey] = _subtype_model(node_subtype_table(tkey), MODELS["node"], "node_uid", dict(ordered), _RESERVED_NODE_COLS)
    return out


@functools.lru_cache(maxsize=64)
def _cached_edge_models(
    fingerprint: str,
    all_keys: tuple[str, ...],
    items: tuple[tuple[str, tuple[tuple[str, FieldSpec], ...]], ...],
) -> dict[str, tuple[type[pw.Model], tuple[tuple[str, str, FieldSpec], ...]]]:
    from kagkit.adapters.store.models import MODELS

    _check_no_collision("edge", all_keys, edge_subtype_table)
    out: dict[str, tuple[type[pw.Model], tuple[tuple[str, str, FieldSpec], ...]]] = {}
    for rkey, ordered in items:
        if ordered:
            out[rkey] = _subtype_model(edge_subtype_table(rkey), MODELS["edge"], "edge_uid", dict(ordered), _RESERVED_EDGE_COLS)
    return out


def node_subtype_models(pack: Pack) -> dict[str, tuple[type[pw.Model], tuple[tuple[str, str, FieldSpec], ...]]]:
    all_keys = tuple(sorted(pack.node_types))
    items = tuple(
        (
            tkey,
            tuple(
                sorted(
                    (fname, fspec)
                    for fname, fspec in tspec.fields.items()
                    if not is_child_attr(tkey, fname, fspec.field_type)
                )
            ),
        )
        for tkey, tspec in sorted(pack.node_types.items())
        if tspec.fields
    )
    return _cached_node_models(pack.raw_fingerprint, all_keys, items)


def edge_subtype_models(pack: Pack) -> dict[str, tuple[type[pw.Model], tuple[tuple[str, str, FieldSpec], ...]]]:
    all_keys = tuple(sorted(pack.rels))
    items = tuple((rkey, tuple(sorted(rspec.fields.items()))) for rkey, rspec in sorted(pack.rels.items()) if rspec.fields)
    return _cached_edge_models(pack.raw_fingerprint, all_keys, items)


def _detail_model_map() -> dict[str, type[pw.Model]]:
    return _cached_detail_models()


def _make_fixed_model(
    table_name: str,
    fk_target: type[pw.Model],
    fk_col: str,
    spec_cols: tuple[tuple[str, str], ...],
    indexes: Sequence[tuple[str, tuple[str, ...]]] = (),
) -> type[pw.Model]:
    attrs: dict[str, Any] = {
        fk_col: pw.ForeignKeyField(fk_target, column_name=fk_col, primary_key=True, on_delete="CASCADE", backref="+"),
    }
    for idx, (cname, ctype) in enumerate(spec_cols):
        attrs[f"c_{idx}"] = pw.IntegerField(column_name=cname, null=True) if ctype == "int" else pw.TextField(column_name=cname, null=True)
    attrs["Meta"] = type("Meta", (), {"table_name": table_name, "legacy_table_names": False, "strict_tables": True})
    model: Any = type(table_name, (pw.Model,), attrs)
    for iname, icols in indexes:
        idx_fields = [getattr(model, fk_col) if c == fk_col else getattr(model, f"c_{next(i for i, (n, _) in enumerate(spec_cols) if n == c)}") for c in icols]
        model.add_index(model.index(*idx_fields, name=iname))
    return model


_EXTRA_VAL_CHECK = (
    "(val_type = 'null' AND val_text IS NULL AND val_int IS NULL AND val_real IS NULL) "
    "OR (val_type = 'bool' AND val_int IN (0, 1) AND val_text IS NULL AND val_real IS NULL) "
    "OR (val_type = 'int' AND val_int IS NOT NULL AND val_text IS NULL AND val_real IS NULL) "
    "OR (val_type = 'float' AND val_real IS NOT NULL AND val_text IS NULL AND val_int IS NULL) "
    "OR (val_type = 'str' AND val_text IS NOT NULL AND val_int IS NULL AND val_real IS NULL) "
    "OR (val_type = 'text' AND val_text IS NOT NULL AND val_int IS NULL AND val_real IS NULL)"
)
_TREE_VAL_CHECK = (
    _EXTRA_VAL_CHECK
    + " OR (val_type IN ('dict', 'list') AND val_text IS NULL AND val_int IS NULL AND val_real IS NULL)"
)


def _make_extra_model(table_name: str, fk_target: type[pw.Model], fk_col: str) -> type[pw.Model]:
    attrs: dict[str, Any] = {
        fk_col: pw.ForeignKeyField(fk_target, column_name=fk_col, on_delete="CASCADE", backref="+"),
        "field": pw.TextField(),
        "val_type": pw.TextField(constraints=[pw.Check("val_type IN ('null','bool','int','float','str','text')")]),
        "val_text": pw.TextField(null=True),
        "val_int": pw.IntegerField(null=True),
        "val_real": pw.FloatField(null=True),
        "Meta": type(
            "Meta",
            (),
            {
                "table_name": table_name,
                "legacy_table_names": False,
                "strict_tables": True,
                "primary_key": pw.CompositeKey(fk_col, "field"),
                "constraints": [pw.Check(_EXTRA_VAL_CHECK, "extra_val_type")],
            },
        ),
    }
    return type(table_name, (pw.Model,), attrs)


def _make_null_model(table_name: str, parent_model: type[pw.Model], fk_col: str) -> type[pw.Model]:
    return type(
        table_name,
        (pw.Model,),
        {
            fk_col: pw.ForeignKeyField(parent_model, column_name=fk_col, on_delete="CASCADE", backref="+"),
            "field": pw.TextField(),
            "Meta": type(
                "Meta",
                (),
                {
                    "table_name": table_name,
                    "legacy_table_names": False,
                    "strict_tables": True,
                    "without_rowid": True,
                    "primary_key": pw.CompositeKey(fk_col, "field"),
                },
            ),
        },
    )


def _make_function_child_models(node_model: type[pw.Model]) -> dict[str, type[pw.Model]]:
    sig_model = type(
        "node_function_signature",
        (pw.Model,),
        {
            "node_uid": pw.ForeignKeyField(node_model, column_name="node_uid", on_delete="CASCADE", index=False, backref="+"),
            "n": pw.IntegerField(constraints=[pw.Check("n >= 0")]),
            "returns": pw.TextField(null=True),
            "Meta": type(
                "Meta",
                (),
                {
                    "table_name": "node_function_signature",
                    "legacy_table_names": False,
                    "strict_tables": True,
                    "primary_key": pw.CompositeKey("node_uid", "n"),
                },
            ),
        },
    )
    param_model = type(
        "node_function_param",
        (pw.Model,),
        {
            "node_uid": pw.IntegerField(),
            "n": pw.IntegerField(constraints=[pw.Check("n >= 0")]),
            "seq": pw.IntegerField(constraints=[pw.Check("seq >= 0")]),
            "name": pw.TextField(),
            "type": pw.TextField(null=True),
            "optional": pw.IntegerField(constraints=[pw.Check("optional IN (0, 1)")]),
            "keywords": pw.IntegerField(constraints=[pw.Check("keywords IN (0, 1)")]),
            "variadic": pw.IntegerField(constraints=[pw.Check("variadic IN (0, 1)")]),
            "Meta": type(
                "Meta",
                (),
                {
                    "table_name": "node_function_param",
                    "legacy_table_names": False,
                    "strict_tables": True,
                    "primary_key": pw.CompositeKey("node_uid", "n", "seq"),
                    "constraints": [
                        pw.SQL("FOREIGN KEY (node_uid, n) REFERENCES node_function_signature(node_uid, n) ON DELETE CASCADE"),
                    ],
                },
            ),
        },
    )
    return {"node_function_signature": sig_model, "node_function_param": param_model}


def _make_gap_child_model(node_model: type[pw.Model]) -> type[pw.Model]:
    model: Any = type(
        "node_gap_candidate",
        (pw.Model,),
        {
            "node_uid": pw.ForeignKeyField(node_model, column_name="node_uid", on_delete="CASCADE", index=False, backref="+"),
            "seq": pw.IntegerField(constraints=[pw.Check("seq >= 0")]),
            "candidate": pw.TextField(),
            "Meta": type(
                "Meta",
                (),
                {
                    "table_name": "node_gap_candidate",
                    "legacy_table_names": False,
                    "strict_tables": True,
                    "primary_key": pw.CompositeKey("node_uid", "seq"),
                },
            ),
        },
    )
    model.add_index(model.index(model.candidate, model.node_uid, name="gap_cand_by_candidate"))
    return model


def _make_table_and_index_child_models(node_model: type[pw.Model]) -> dict[str, type[pw.Model]]:
    key_model = type(
        "node_table_key",
        (pw.Model,),
        {
            "node_uid": pw.ForeignKeyField(node_model, column_name="node_uid", on_delete="CASCADE", index=False, backref="+"),
            "seq": pw.IntegerField(constraints=[pw.Check("seq >= 0")]),
            "kind": pw.TextField(),
            "name": pw.TextField(),
            "Meta": type(
                "Meta",
                (),
                {
                    "table_name": "node_table_key",
                    "legacy_table_names": False,
                    "strict_tables": True,
                    "primary_key": pw.CompositeKey("node_uid", "seq"),
                },
            ),
        },
    )
    col_model: Any = type(
        "node_table_key_column",
        (pw.Model,),
        {
            "node_uid": pw.IntegerField(),
            "key_seq": pw.IntegerField(constraints=[pw.Check("key_seq >= 0")]),
            "seq": pw.IntegerField(constraints=[pw.Check("seq >= 0")]),
            "column": pw.TextField(),
            "Meta": type(
                "Meta",
                (),
                {
                    "table_name": "node_table_key_column",
                    "legacy_table_names": False,
                    "strict_tables": True,
                    "primary_key": pw.CompositeKey("node_uid", "key_seq", "seq"),
                    "constraints": [
                        pw.SQL("FOREIGN KEY (node_uid, key_seq) REFERENCES node_table_key(node_uid, seq) ON DELETE CASCADE"),
                    ],
                },
            ),
        },
    )
    col_model.add_index(col_model.index(col_model.column, col_model.node_uid, name="table_key_col_by_column"))
    list_check = "list IN ('coverage','inputs','methods','analyzers','unaccounted')"
    idx_model: Any = type(
        "node_source_index_entry",
        (pw.Model,),
        {
            "node_uid": pw.ForeignKeyField(node_model, column_name="node_uid", on_delete="CASCADE", index=False, backref="+"),
            "list": pw.TextField(constraints=[pw.Check(list_check)]),
            "seq": pw.IntegerField(constraints=[pw.Check("seq >= 0")]),
            "name": pw.TextField(),
            "value": pw.TextField(),
            "Meta": type(
                "Meta",
                (),
                {
                    "table_name": "node_source_index_entry",
                    "legacy_table_names": False,
                    "strict_tables": True,
                    "primary_key": pw.CompositeKey("node_uid", "list", "seq"),
                },
            ),
        },
    )
    idx_model.add_index(idx_model.index(idx_model.list, idx_model.name, idx_model.node_uid, name="source_idx_by_list_name"))
    return {
        "node_table_key": key_model,
        "node_table_key_column": col_model,
        "node_source_index_entry": idx_model,
    }


@functools.cache
def _cached_detail_models() -> dict[str, type[pw.Model]]:
    from kagkit.adapters.store.models import MODELS

    source_setting = type(
        "source_setting",
        (pw.Model,),
        {
            "source_uid": pw.ForeignKeyField(MODELS["source"], column_name="source_uid", on_delete="CASCADE", backref="+"),
            "entry_id": pw.IntegerField(),
            "parent_id": pw.IntegerField(null=True),
            "key_name": pw.TextField(null=True),
            "seq": pw.IntegerField(null=True),
            "val_type": pw.TextField(constraints=[pw.Check("val_type IN ('str','text','int','float','bool','null','list','dict')")]),
            "val_text": pw.TextField(null=True),
            "val_int": pw.IntegerField(null=True),
            "val_real": pw.FloatField(null=True),
            "Meta": type(
                "Meta",
                (),
                {
                    "table_name": "source_setting",
                    "legacy_table_names": False,
                    "strict_tables": True,
                    "primary_key": pw.CompositeKey("source_uid", "entry_id"),
                    "constraints": [
                        pw.Check(_TREE_VAL_CHECK, "tree_val_type"),
                        pw.SQL("FOREIGN KEY (source_uid, parent_id) REFERENCES source_setting(source_uid, entry_id) ON DELETE CASCADE"),
                    ],
                },
            ),
        },
    )
    chunk_locator: Any = _make_fixed_model(
        "chunk_locator", MODELS["chunk"], "chunk_uid", LOCATOR_COLS,
        indexes=(("chunk_locator_by_doc", ("doc_id", "chunk_uid")), ("chunk_loc_by_path", ("path", "chunk_uid"))),
    )
    chunk_locator.add_index(chunk_locator.index(chunk_locator.chunk_uid, name="chunk_locator_without_doc").where(chunk_locator.c_4.is_null()))
    return {
        "source_setting": source_setting,
        "evidence_locator": _make_fixed_model(
            "evidence_locator", MODELS["evidence"], "evidence_uid", LOCATOR_COLS,
            indexes=(("ev_loc_by_doc", ("doc_id", "evidence_uid")), ("ev_loc_by_path", ("path", "evidence_uid"))),
        ),
        "evidence_locator_extra": _make_extra_model("evidence_locator_extra", MODELS["evidence"], "evidence_uid"),
        "evidence_anchor": _make_fixed_model("evidence_anchor", MODELS["evidence"], "evidence_uid", ANCHOR_COLS),
        "evidence_anchor_extra": _make_extra_model("evidence_anchor_extra", MODELS["evidence"], "evidence_uid"),
        "chunk_locator": chunk_locator,
        "chunk_locator_extra": _make_extra_model("chunk_locator_extra", MODELS["chunk"], "chunk_uid"),
        "chunk_anchor": _make_fixed_model("chunk_anchor", MODELS["chunk"], "chunk_uid", ANCHOR_COLS),
        "chunk_anchor_extra": _make_extra_model("chunk_anchor_extra", MODELS["chunk"], "chunk_uid"),
        "null_node_attr": _make_null_model("null_node_attr", MODELS["node"], "node_uid"),
        "null_edge_attr": _make_null_model("null_edge_attr", MODELS["edge"], "edge_uid"),
        **_make_function_child_models(MODELS["node"]),
        "node_gap_candidate": _make_gap_child_model(MODELS["node"]),
        **_make_table_and_index_child_models(MODELS["node"]),
    }


def detail_models() -> tuple[type[pw.Model], ...]:
    return tuple(_detail_model_map().values())


def subtype_rules_and_views(pack: Pack) -> list[str]:
    stmts: list[str] = []
    for tkey in sorted(node_subtype_models(pack)):
        tbl = node_subtype_table(tkey)
        vw = node_subtype_view(tkey)
        qtbl, qvw, qkey = quote_ident(tbl), quote_ident(vw), quote_literal(tkey)
        stmts.append(f"CREATE VIEW {qvw} AS SELECT n.id AS node_id, s.* FROM {qtbl} s JOIN node n ON n.uid = s.node_uid")
        for timing in ("INSERT", "UPDATE"):
            qtrg = quote_ident(f"trg_{vw}_type_{timing.lower()}")
            stmts.append(
                f"CREATE TRIGGER {qtrg} BEFORE {timing} ON {qtbl} "
                f"WHEN (SELECT type FROM node WHERE uid = NEW.node_uid) <> {qkey} "
                "BEGIN SELECT RAISE(ABORT, 'subtype_mismatch'); END"
            )
    for rkey in sorted(edge_subtype_models(pack)):
        tbl = edge_subtype_table(rkey)
        vw = edge_subtype_view(rkey)
        qtbl, qvw, qkey = quote_ident(tbl), quote_ident(vw), quote_literal(rkey)
        stmts.append(
            f"CREATE VIEW {qvw} AS SELECT s.id AS src, d.id AS dst, a.* FROM {qtbl} a "
            "JOIN edge_row e ON e.uid = a.edge_uid JOIN node s ON s.uid = e.src JOIN node d ON d.uid = e.dst"
        )
        for timing in ("INSERT", "UPDATE"):
            qtrg = quote_ident(f"trg_{vw}_type_{timing.lower()}")
            stmts.append(
                f"CREATE TRIGGER {qtrg} BEFORE {timing} ON {qtbl} "
                f"WHEN (SELECT rel FROM edge_row WHERE uid = NEW.edge_uid) <> {qkey} "
                "BEGIN SELECT RAISE(ABORT, 'subtype_mismatch'); END"
            )
    return stmts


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
        return bool(val_int)
    if val_type == "int":
        return val_int
    if val_type == "float":
        return val_real
    if val_type == "text":
        return json.loads(val_text) if val_text is not None else None
    return val_text if val_text is not None else ""


def _parse_obj(raw: Any) -> dict[str, Any]:
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return raw
    obj = json.loads(str(raw))
    if not isinstance(obj, dict):
        raise sqlite3.IntegrityError("attrs")
    return obj


def _encode_tree(source_uid: int, data: dict[str, Any]) -> list[tuple[Any, ...]]:
    rows: list[tuple[Any, ...]] = []
    counter = 0

    def walk(node: Any, parent_id: int | None, key_name: str | None, seq: int | None) -> None:
        nonlocal counter
        counter += 1
        eid = counter
        if isinstance(node, dict):
            rows.append((source_uid, eid, parent_id, key_name, seq, "dict", None, None, None))
            for k, v in sorted(node.items()):
                walk(v, eid, str(k), None)
        elif isinstance(node, list):
            rows.append((source_uid, eid, parent_id, key_name, seq, "list", None, None, None))
            for idx, v in enumerate(node):
                walk(v, eid, None, idx)
        else:
            vt, vt_s, vi, vr = _encode_scalar(node)
            if vt == "text":
                vt = "str"
            rows.append((source_uid, eid, parent_id, key_name, seq, vt, vt_s, vi, vr))

    for k, v in sorted(data.items()):
        walk(v, None, str(k), None)
    return rows


def _decode_tree(entries: Sequence[tuple[Any, ...]]) -> dict[str, Any]:
    if not entries:
        return {}
    values: dict[int, Any] = {}
    meta: dict[int, tuple[int | None, str | None, int | None, str]] = {}
    for eid, parent_id, key_name, seq, val_type, val_text, val_int, val_real in sorted(entries, key=lambda r: int(r[0])):
        ei = int(eid)
        vt = str(val_type)
        meta[ei] = (None if parent_id is None else int(parent_id), key_name, None if seq is None else int(seq), vt)
        if vt == "dict":
            values[ei] = {}
        elif vt == "list":
            values[ei] = []
        else:
            values[ei] = _decode_scalar(vt, val_text, val_int, val_real)
    root: dict[str, Any] = {}
    for ei in sorted(meta):
        parent_id, key_name, seq, _ = meta[ei]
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


def _coerce_typed(val: Any, fspec: FieldSpec) -> Any:
    if val is None:
        if fspec.required:
            raise sqlite3.IntegrityError("attrs")
        return None
    ft = fspec.field_type
    if too_large(val):
        raise sqlite3.IntegrityError("attrs")
    if ft == "text":
        if not isinstance(val, str):
            raise sqlite3.IntegrityError("attrs")
        return val
    if ft == "int":
        if isinstance(val, bool) or not isinstance(val, int):
            raise sqlite3.IntegrityError("attrs")
        return val
    if ft == "float":
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise sqlite3.IntegrityError("attrs")
        return val
    if ft == "bool":
        if not isinstance(val, bool):
            raise sqlite3.IntegrityError("attrs")
        return 1 if val else 0
    if ft == "date":
        if not isinstance(val, str) or not _is_iso_date(val) or "\x00" in val:
            raise sqlite3.IntegrityError("attrs")
        return val
    raise sqlite3.IntegrityError("attrs")


def _split_fixed(
    uid: int,
    data: dict[str, Any],
    spec_cols: tuple[tuple[str, str], ...],
    types_map: dict[str, str],
) -> tuple[tuple[Any, ...], list[tuple[Any, ...]]]:
    fixed: list[Any] = [uid]
    used: set[str] = set()
    extras: list[tuple[Any, ...]] = []
    for cname, ctype in spec_cols:
        if cname not in data:
            fixed.append(None)
            continue
        val = data[cname]
        if val is None:
            fixed.append(None)
            extras.append((uid, cname, "null", None, None, None))
            used.add(cname)
        elif ctype == "int" and not isinstance(val, bool) and isinstance(val, int):
            fixed.append(val)
            used.add(cname)
        elif ctype == "text" and isinstance(val, str):
            fixed.append(val)
            used.add(cname)
        else:
            fixed.append(None)
            vt, vt_s, vi, vr = _encode_scalar(val)
            extras.append((uid, cname, vt, vt_s, vi, vr))
            used.add(cname)
    for cname, val in sorted(data.items()):
        if cname not in used:
            vt, vt_s, vi, vr = _encode_scalar(val)
            extras.append((uid, str(cname), vt, vt_s, vi, vr))
    return tuple(fixed), sorted(extras, key=lambda extra: str(extra[1]))


def _add_batch(
    db: Any,
    model: type[pw.Model],
    items: list[tuple[dict[str, Any], tuple[Any, ...]]],
    table: str,
    *,
    upsert: bool = False,
) -> list[tuple[str, dict[str, Any], Exception]]:
    from kagkit.adapters.store.rows import add, batch, put

    if not items:
        return []
    write_fn = put if upsert else add
    width = len(model._meta.sorted_fields)
    refused: list[tuple[str, dict[str, Any], Exception]] = []
    for some in pw.chunked(items, batch(db, width)):
        try:
            write_fn(db, model, [line for _, line in some])
        except _REFUSES:
            for row, line in some:
                try:
                    write_fn(db, model, [line])
                except _REFUSES as exc:
                    refused.append((table, row, exc))
    return refused


def _each_row_once(refused: list[tuple[str, dict[str, Any], Exception]]) -> list[tuple[str, dict[str, Any], Exception]]:
    """A row may have several child lines: its first refusal tells enough."""
    first: dict[int, tuple[str, dict[str, Any], Exception]] = {}
    for one in refused:
        first.setdefault(id(one[1]), one)
    return list(first.values())


def _write_source_details(
    db: Any, details: Mapping[str, type[pw.Model]], uid_rows: Sequence[tuple[int, dict[str, Any]]],
) -> list[tuple[str, dict[str, Any], Exception]]:
    refused: list[tuple[str, dict[str, Any], Exception]] = []
    setting_rows: list[tuple[dict[str, Any], tuple[Any, ...]]] = []
    for uid, row in uid_rows:
        try:
            data = _parse_obj(row.get("settings_json"))
        except (ValueError, TypeError, sqlite3.IntegrityError) as exc:
            refused.append(("source", row, exc))
            continue
        setting_rows.extend((row, line) for line in _encode_tree(uid, data))
    refused.extend(_add_batch(db, details["source_setting"], setting_rows, "source"))
    return _each_row_once(refused)


def _queue_node_children(
    tkey: str,
    uid: int,
    row: dict[str, Any],
    attrs: dict[str, Any],
    tspec: Any,
    child_rows: dict[str, list[tuple[dict[str, Any], tuple[Any, ...]]]],
) -> None:
    wanted = CHILD_ATTR_FIELDS.get(tkey)
    if not wanted:
        return
    for fname in wanted:
        fspec = tspec.fields.get(fname)
        if fspec is None:
            continue
        if fspec.required and attrs.get(fname) is None:
            raise sqlite3.IntegrityError(f"missing required field {fname!r}")
    if tkey == "function" and attrs.get("signature") is not None:
        try:
            sigs, params = encode_signature(attrs["signature"])
        except ValueError as exc:
            raise sqlite3.IntegrityError(str(exc)) from exc
        child_rows.setdefault("node_function_signature", []).extend((row, (uid, *s)) for s in sigs)
        child_rows.setdefault("node_function_param", []).extend((row, (uid, *p)) for p in params)
    elif tkey == "gap" and attrs.get("candidates") is not None:
        try:
            cands = encode_gap_candidates(attrs["candidates"])
        except ValueError as exc:
            raise sqlite3.IntegrityError(str(exc)) from exc
        child_rows.setdefault("node_gap_candidate", []).extend((row, (uid, seq, cand)) for seq, cand in cands)
    elif tkey == "table" and attrs.get("indexes") is not None:
        try:
            tkeys, tcols = encode_table_indexes(attrs["indexes"])
        except ValueError as exc:
            raise sqlite3.IntegrityError(str(exc)) from exc
        child_rows.setdefault("node_table_key", []).extend((row, (uid, *k)) for k in tkeys)
        child_rows.setdefault("node_table_key_column", []).extend((row, (uid, *c)) for c in tcols)
    elif tkey == "source_index":
        for lname in SOURCE_INDEX_LISTS:
            if attrs.get(lname) is None:
                continue
            try:
                entries = encode_source_index_list(lname, attrs[lname])
            except ValueError as exc:
                raise sqlite3.IntegrityError(str(exc)) from exc
            child_rows.setdefault("node_source_index_entry", []).extend((row, (uid, *e)) for e in entries)


def _write_node_details(
    db: Any, details: Mapping[str, type[pw.Model]], uid_rows: Sequence[tuple[int, dict[str, Any]]], pack: Pack, *, upsert: bool = False,
) -> list[tuple[str, dict[str, Any], Exception]]:
    from kagkit.adapters.store.rows import add

    refused: list[tuple[str, dict[str, Any], Exception]] = []
    models = node_subtype_models(pack)
    grouped: dict[str, list[tuple[dict[str, Any], tuple[Any, ...]]]] = {}
    child_rows: dict[str, list[tuple[dict[str, Any], tuple[Any, ...]]]] = {}
    null_nodes: list[tuple[int, str]] = []
    for uid, row in uid_rows:
        tkey = str(row["type"])
        tspec = pack.node_types.get(tkey)
        if tspec is None:
            continue
        try:
            attrs = _parse_obj(row.get("attrs_json"))
            if set(attrs) - set(tspec.fields):
                raise sqlite3.IntegrityError("attrs")
            if tkey not in models and tkey not in CHILD_ATTR_FIELDS:
                if attrs:
                    raise sqlite3.IntegrityError("attrs")
                continue
            row_nulls = [(uid, str(fname)) for fname, fval in attrs.items() if fval is None]
            row_line: tuple[Any, ...] | None = None
            if tkey in models:
                _, ordered = models[tkey]
                row_line = (uid, *(_coerce_typed(attrs.get(fname), fspec) for fname, _col, fspec in ordered))
            row_children: dict[str, list[tuple[dict[str, Any], tuple[Any, ...]]]] = {}
            _queue_node_children(tkey, uid, row, attrs, tspec, row_children)
            null_nodes.extend(row_nulls)
            if row_line is not None:
                grouped.setdefault(tkey, []).append((row, row_line))
            for ctable, citems in row_children.items():
                child_rows.setdefault(ctable, []).extend(citems)
        except (ValueError, TypeError, sqlite3.IntegrityError) as exc:
            refused.append(("node", row, exc))
    for tkey, items in grouped.items():
        refused.extend(_add_batch(db, models[tkey][0], items, "node", upsert=upsert))
    for ctable, items in child_rows.items():
        refused.extend(_add_batch(db, details[ctable], items, "node"))
    if null_nodes:
        add(db, details["null_node_attr"], null_nodes)
    return _each_row_once(refused)


def _write_edge_details(
    db: Any, details: Mapping[str, type[pw.Model]], uid_rows: Sequence[tuple[int, dict[str, Any]]], pack: Pack, *, upsert: bool = False,
) -> list[tuple[str, dict[str, Any], Exception]]:
    from kagkit.adapters.store.rows import add

    refused: list[tuple[str, dict[str, Any], Exception]] = []
    models = edge_subtype_models(pack)
    grouped_e: dict[str, list[tuple[dict[str, Any], tuple[Any, ...]]]] = {}
    null_edges: list[tuple[int, str]] = []
    for uid, row in uid_rows:
        raw_attrs = row.get("attrs_json")
        if raw_attrs in (None, "", "{}"):
            continue
        rkey = str(row["rel"])
        rspec = pack.rels.get(rkey)
        if rspec is None:
            continue
        try:
            attrs = _parse_obj(raw_attrs)
            if not attrs:
                continue
            if set(attrs) - set(rspec.fields) or rkey not in models:
                raise sqlite3.IntegrityError("attrs")
            for fname, fval in attrs.items():
                if fval is None:
                    null_edges.append((uid, str(fname)))
            _, ordered = models[rkey]
            line = (uid, *(_coerce_typed(attrs.get(fname), fspec) for fname, _col, fspec in ordered))
            grouped_e.setdefault(rkey, []).append((row, line))
        except (ValueError, TypeError, sqlite3.IntegrityError) as exc:
            refused.append(("edge", row, exc))
    for rkey, items in grouped_e.items():
        refused.extend(_add_batch(db, models[rkey][0], items, "edge", upsert=upsert))
    if null_edges:
        add(db, details["null_edge_attr"], null_edges)
    return refused


def _write_locator_anchor_details(
    db: Any, details: Mapping[str, type[pw.Model]], table: str, uid_rows: Sequence[tuple[int, dict[str, Any]]], *, upsert: bool = False,
) -> list[tuple[str, dict[str, Any], Exception]]:
    refused: list[tuple[str, dict[str, Any], Exception]] = []
    prefix = "evidence" if table == "evidence" else "chunk"
    lines: dict[str, list[tuple[dict[str, Any], tuple[Any, ...]]]] = {
        "locator": [], "locator_extra": [], "anchor": [], "anchor_extra": [],
    }
    for uid, row in uid_rows:
        try:
            loc_data = _parse_obj(row.get("locator_json"))
            anc_data = _parse_obj(row.get("anchor_json"))
        except (ValueError, TypeError, sqlite3.IntegrityError) as exc:
            refused.append((table, row, exc))
            continue
        lf, le = _split_fixed(uid, loc_data, LOCATOR_COLS, _LOC_TYPES)
        af, ae = _split_fixed(uid, anc_data, ANCHOR_COLS, _ANC_TYPES)
        lines["locator"].append((row, lf))
        lines["locator_extra"].extend((row, line) for line in le)
        lines["anchor"].append((row, af))
        lines["anchor_extra"].extend((row, line) for line in ae)
    for part, some in lines.items():
        refused.extend(_add_batch(db, details[f"{prefix}_{part}"], some, table, upsert=upsert and part in ("locator", "anchor")))
    return _each_row_once(refused)


def write_details(
    db: Any,
    table: str,
    uid_rows: Sequence[tuple[int, dict[str, Any]]],
    pack: Pack,
    *,
    upsert: bool = False,
) -> list[tuple[str, dict[str, Any], Exception]]:
    """Writes normalized subtype/child rows for inserted core rows (or upserts 1:1 tables when `upsert=True`)."""
    if not uid_rows or table not in _DETAIL_TABLES:
        return []
    details = _detail_model_map()
    if table == "source":
        return _write_source_details(db, details, uid_rows)
    if table == "node":
        return _write_node_details(db, details, uid_rows, pack, upsert=upsert)
    if table == "edge":
        return _write_edge_details(db, details, uid_rows, pack, upsert=upsert)
    return _write_locator_anchor_details(db, details, table, uid_rows, upsert=upsert)


def delete_child_details(db: Any, table: str, uid_rows: Sequence[tuple[int, dict[str, Any]]], pack: Pack) -> None:
    """Deletes only 1:N child rows (and emptied edge subtype rows) relevant to the updated rows' types."""
    if not uid_rows or table not in _DETAIL_TABLES:
        return
    from kagkit.adapters.store.rows import take

    details = _detail_model_map()
    uids = [uid for uid, _ in uid_rows]
    if table == "source":
        take(db, details["source_setting"], uids, "source_uid")
        return
    if table == "node":
        take(db, details["null_node_attr"], uids, "node_uid")
        by_type: dict[str, list[int]] = {}
        for uid, row in uid_rows:
            by_type.setdefault(str(row["type"]), []).append(uid)
        if fn_uids := by_type.get("function"):
            take(db, details["node_function_signature"], fn_uids, "node_uid")
        if gap_uids := by_type.get("gap"):
            take(db, details["node_gap_candidate"], gap_uids, "node_uid")
        if tbl_uids := by_type.get("table"):
            take(db, details["node_table_key"], tbl_uids, "node_uid")
        if idx_uids := by_type.get("source_index"):
            take(db, details["node_source_index_entry"], idx_uids, "node_uid")
        return
    if table == "edge":
        take(db, details["null_edge_attr"], uids, "edge_uid")
        models = edge_subtype_models(pack)
        cleared_by_rel: dict[str, list[int]] = {}
        for uid, row in uid_rows:
            if row.get("attrs_json") in (None, "", "{}"):
                rkey = str(row["rel"])
                if rkey in models:
                    cleared_by_rel.setdefault(rkey, []).append(uid)
        for rkey, r_uids in cleared_by_rel.items():
            take(db, models[rkey][0], r_uids, "edge_uid")
        return
    fk = f"{table}_uid"
    for suffix in ("locator_extra", "anchor_extra"):
        take(db, details[f"{table}_{suffix}"], uids, fk)


def delete_details(db: Any, table: str, uids: Collection[int], pack: Pack) -> None:
    """Deletes existing normalized detail/subtype rows for `uids` (for in-place updates)."""
    if not uids or table not in _DETAIL_TABLES:
        return
    from kagkit.adapters.store.rows import take

    details = _detail_model_map()
    if table == "source":
        take(db, details["source_setting"], uids, "source_uid")
        return
    if table == "node":
        for model, _ in node_subtype_models(pack).values():
            take(db, model, uids, "node_uid")
        take(db, details["null_node_attr"], uids, "node_uid")
        take(db, details["node_function_signature"], uids, "node_uid")
        take(db, details["node_gap_candidate"], uids, "node_uid")
        take(db, details["node_table_key"], uids, "node_uid")
        take(db, details["node_source_index_entry"], uids, "node_uid")
        return
    if table == "edge":
        for model, _ in edge_subtype_models(pack).values():
            take(db, model, uids, "edge_uid")
        take(db, details["null_edge_attr"], uids, "edge_uid")
        return
    fk = f"{table}_uid"
    for suffix in ("locator", "locator_extra", "anchor", "anchor_extra"):
        take(db, details[f"{table}_{suffix}"], uids, fk)


@functools.lru_cache(maxsize=512)
def _compiled_select_in_sql(table: str, key_col: str, col_names: tuple[str, ...], bucket_size: int) -> str:
    quoted_cols = ", ".join(quote_ident(c) for c in col_names)
    qtbl, qkey = quote_ident(table), quote_ident(key_col)
    marks = ", ".join("?" * bucket_size)
    return f"SELECT {quoted_cols} FROM {qtbl} WHERE {qkey} IN ({marks})"


def _select_chunked(conn: sqlite3.Connection, table: str, key_col: str, col_names: Sequence[str], keys: Sequence[Any]) -> list[tuple[Any, ...]]:
    key_list = list(keys)
    if not key_list:
        return []
    cols_t = tuple(col_names)
    limit = chunk_limit(conn, CHUNK_SIZE)
    out: list[tuple[Any, ...]] = []
    for chunk in pw.chunked(key_list, limit):
        padded = pad_in_bucket(list(chunk), limit)
        sql = _compiled_select_in_sql(table, key_col, cols_t, len(padded))
        out.extend(conn.execute(sql, padded).fetchall())
    return out


def _hydrate_sources(conn: sqlite3.Connection, uid_rows: Sequence[tuple[int, dict[str, Any]]]) -> None:
    uids = sorted({uid for uid, _ in uid_rows})
    entries_by_uid: dict[int, list[tuple[Any, ...]]] = {}
    cols_s = ("source_uid", "entry_id", "parent_id", "key_name", "seq", "val_type", "val_text", "val_int", "val_real")
    for row_t in _select_chunked(conn, "source_setting", "source_uid", cols_s, uids):
        entries_by_uid.setdefault(int(row_t[0]), []).append(row_t[1:])
    for uid, row in uid_rows:
        row["settings_json"] = canonical_json(_decode_tree(entries_by_uid.get(uid, ())))


@dataclass(frozen=True)
class _VocabMeta:
    schema_version: int
    total_changes: int
    node_tables: dict[str, str]
    node_fields: dict[str, list[tuple[str, str]]]
    node_bools: dict[str, set[str]]
    node_loaded: set[str]
    rel_tables: dict[str, str]
    rel_fields: dict[str, list[tuple[str, str]]]
    rel_bools: dict[str, set[str]]
    rel_loaded: set[str]


_VOCAB_CACHE: list[tuple[sqlite3.Connection, _VocabMeta]] = []
_MAX_VOCAB_CACHE = 8


def _vocab_cache_for(conn: sqlite3.Connection) -> _VocabMeta:
    cur_changes = conn.total_changes
    for cached_conn, meta in _VOCAB_CACHE:
        if cached_conn is conn and meta.total_changes == cur_changes:
            return meta
    schema_version = int(conn.execute("PRAGMA schema_version").fetchone()[0])
    alive: list[tuple[sqlite3.Connection, _VocabMeta]] = []
    for cached_conn, meta in _VOCAB_CACHE:
        if cached_conn is conn:
            if meta.schema_version == schema_version:
                updated = _VocabMeta(
                    schema_version, cur_changes,
                    meta.node_tables, meta.node_fields, meta.node_bools, meta.node_loaded,
                    meta.rel_tables, meta.rel_fields, meta.rel_bools, meta.rel_loaded,
                )
                alive.append((conn, updated))
                _VOCAB_CACHE[:] = [*alive, *((c, m) for c, m in _VOCAB_CACHE if c is not conn)][-_MAX_VOCAB_CACHE:]
                return updated
            continue
        try:
            _ = cached_conn.total_changes
            alive.append((cached_conn, meta))
        except sqlite3.ProgrammingError:
            continue
    found = _VocabMeta(schema_version, cur_changes, {}, {}, {}, set(), {}, {}, {}, set())
    alive.append((conn, found))
    _VOCAB_CACHE[:] = alive[-_MAX_VOCAB_CACHE:]
    return found


def _ensure_node_vocab(conn: sqlite3.Connection, tkeys: Iterable[str]) -> _VocabMeta:
    meta = _vocab_cache_for(conn)
    missing = sorted(set(tkeys) - meta.node_loaded)
    if missing:
        trows = _select_chunked(conn, "vocab_node_type", "key", ("key", "subtype_table"), missing)
        frows = _select_chunked(conn, "vocab_node_field", "node_type", ("node_type", "name", "col_name", "field_type"), missing)
        for k, t in trows:
            if t:
                meta.node_tables[str(k)] = str(t)
        for tkey, fname, cname, ftype in frows:
            meta.node_fields.setdefault(str(tkey), []).append((str(fname), str(cname)))
            if ftype == "bool":
                meta.node_bools.setdefault(str(tkey), set()).add(str(fname))
        if trows or frows:
            meta.node_loaded.update(missing)
    return meta


def _ensure_rel_vocab(conn: sqlite3.Connection, rkeys: Iterable[str]) -> _VocabMeta:
    meta = _vocab_cache_for(conn)
    missing = sorted(set(rkeys) - meta.rel_loaded)
    if missing:
        rrows = _select_chunked(conn, "vocab_rel", "key", ("key", "subtype_table"), missing)
        frows = _select_chunked(conn, "vocab_rel_field", "rel", ("rel", "name", "col_name", "field_type"), missing)
        for k, t in rrows:
            if t:
                meta.rel_tables[str(k)] = str(t)
        for rkey, fname, cname, ftype in frows:
            meta.rel_fields.setdefault(str(rkey), []).append((str(fname), str(cname)))
            if ftype == "bool":
                meta.rel_bools.setdefault(str(rkey), set()).add(str(fname))
        if rrows or frows:
            meta.rel_loaded.update(missing)
    return meta


def _hydrate_node_children(
    conn: sqlite3.Connection,
    by_type: Mapping[str, Sequence[tuple[int, dict[str, Any]]]],
    fetched_by_type: dict[str, dict[int, dict[str, Any]]],
) -> None:
    if "function" in by_type:
        uids = sorted({uid for uid, _ in by_type["function"]})
        sigs_by_uid: dict[int, list[SigRow]] = {}
        params_by_uid: dict[int, list[ParamRow]] = {}
        for uid_v, n, ret in _select_chunked(conn, "node_function_signature", "node_uid", ("node_uid", "n", "returns"), uids):
            sigs_by_uid.setdefault(int(uid_v), []).append((int(n), None if ret is None else str(ret)))
        pcols = ("node_uid", "n", "seq", "name", "type", "optional", "keywords", "variadic")
        for uid_v, n, seq, name, kind, opt, kw, var in _select_chunked(conn, "node_function_param", "node_uid", pcols, uids):
            params_by_uid.setdefault(int(uid_v), []).append((int(n), int(seq), str(name), None if kind is None else str(kind), int(opt), int(kw), int(var)))
        bucket = fetched_by_type.setdefault("function", {})
        for uid_v, sigs in sigs_by_uid.items():
            bucket.setdefault(uid_v, {})["signature"] = decode_signature(sigs, params_by_uid.get(uid_v, ()))
    if "gap" in by_type:
        uids = sorted({uid for uid, _ in by_type["gap"]})
        cands_by_uid: dict[int, list[tuple[int, str]]] = {}
        for uid_v, seq, cand in _select_chunked(conn, "node_gap_candidate", "node_uid", ("node_uid", "seq", "candidate"), uids):
            cands_by_uid.setdefault(int(uid_v), []).append((int(seq), str(cand)))
        bucket = fetched_by_type.setdefault("gap", {})
        for uid_v, cands in cands_by_uid.items():
            bucket.setdefault(uid_v, {})["candidates"] = decode_gap_candidates(cands)
    if "table" in by_type:
        uids = sorted({uid for uid, _ in by_type["table"]})
        keys_by_uid: dict[int, list[TableKeyRow]] = {}
        cols_by_uid: dict[int, list[TableKeyColRow]] = {}
        for uid_v, seq, kind, name in _select_chunked(conn, "node_table_key", "node_uid", ("node_uid", "seq", "kind", "name"), uids):
            keys_by_uid.setdefault(int(uid_v), []).append((int(seq), str(kind), str(name)))
        for uid_v, kseq, seq, col in _select_chunked(conn, "node_table_key_column", "node_uid", ("node_uid", "key_seq", "seq", "column"), uids):
            cols_by_uid.setdefault(int(uid_v), []).append((int(kseq), int(seq), str(col)))
        bucket = fetched_by_type.setdefault("table", {})
        for uid_v, tkeys in keys_by_uid.items():
            bucket.setdefault(uid_v, {})["indexes"] = decode_table_indexes(tkeys, cols_by_uid.get(uid_v, ()))
    if "source_index" in by_type:
        uids = sorted({uid for uid, _ in by_type["source_index"]})
        idx_by_uid: dict[tuple[int, str], list[tuple[int, str, str]]] = {}
        for uid_v, lname, seq, name, val in _select_chunked(conn, "node_source_index_entry", "node_uid", ("node_uid", "list", "seq", "name", "value"), uids):
            idx_by_uid.setdefault((int(uid_v), str(lname)), []).append((int(seq), str(name), str(val)))
        bucket = fetched_by_type.setdefault("source_index", {})
        for (uid_v, lname), entries in idx_by_uid.items():
            bucket.setdefault(uid_v, {})[lname] = decode_source_index_list(lname, entries)


def _hydrate_nodes(conn: sqlite3.Connection, uid_rows: Sequence[tuple[int, dict[str, Any]]]) -> None:
    by_type: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for uid, row in uid_rows:
        by_type.setdefault(str(row["type"]), []).append((uid, row))
    vocab = _ensure_node_vocab(conn, by_type)
    fetched_by_type: dict[str, dict[int, dict[str, Any]]] = {}
    for tkey, items in by_type.items():
        pairs_f = sorted(vocab.node_fields.get(tkey, ()))
        if not pairs_f:
            fetched_by_type[tkey] = {}
            continue
        tbl = vocab.node_tables.get(tkey) or node_subtype_table(tkey)
        uids = sorted({uid for uid, _ in items})
        bset = vocab.node_bools.get(tkey, set())
        fnames = [fn for fn, _ in pairs_f]
        cnames = [cn for _, cn in pairs_f]
        fetched: dict[int, dict[str, Any]] = {}
        for vals in _select_chunked(conn, tbl, "node_uid", ["node_uid", *cnames], uids):
            uid_v = int(vals[0])
            d: dict[str, Any] = {}
            for fname, val in zip(fnames, vals[1:]):
                if val is not None:
                    d[fname] = bool(val) if fname in bset else val
            fetched[uid_v] = d
        for uid_n, fname_n in _select_chunked(conn, "null_node_attr", "node_uid", ["node_uid", "field"], uids):
            fetched.setdefault(int(uid_n), {})[str(fname_n)] = None
        fetched_by_type[tkey] = fetched
    _hydrate_node_children(conn, by_type, fetched_by_type)
    for tkey, items in by_type.items():
        fetched = fetched_by_type.get(tkey, {})
        for uid, row in items:
            row["attrs_json"] = canonical_json(fetched.get(uid, {}))


def _hydrate_edges(conn: sqlite3.Connection, uid_rows: Sequence[tuple[int, dict[str, Any]]]) -> None:
    by_rel: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for uid, row in uid_rows:
        by_rel.setdefault(str(row["rel"]), []).append((uid, row))
    vocab = _ensure_rel_vocab(conn, by_rel)
    for rkey, items in by_rel.items():
        pairs_e = sorted(vocab.rel_fields.get(rkey, ()))
        if not pairs_e:
            continue
        tbl = vocab.rel_tables.get(rkey) or edge_subtype_table(rkey)
        uids = sorted({uid for uid, _ in items})
        bset = vocab.rel_bools.get(rkey, set())
        fnames_e = [fn for fn, _ in pairs_e]
        cnames_e = [cn for _, cn in pairs_e]
        fetched_e: dict[int, dict[str, Any]] = {}
        for vals in _select_chunked(conn, tbl, "edge_uid", ["edge_uid", *cnames_e], uids):
            uid_v = int(vals[0])
            d: dict[str, Any] = {}
            for fname, val in zip(fnames_e, vals[1:]):
                if val is not None:
                    d[fname] = bool(val) if fname in bset else val
            if d:
                fetched_e[uid_v] = d
        for uid_e, fname_e in _select_chunked(conn, "null_edge_attr", "edge_uid", ["edge_uid", "field"], uids):
            fetched_e.setdefault(int(uid_e), {})[str(fname_e)] = None
        for uid, row in items:
            if uid in fetched_e:
                row["attrs_json"] = canonical_json(fetched_e[uid])


def _hydrate_locator_anchor(
    conn: sqlite3.Connection, table: str, uid_rows: Sequence[tuple[int, dict[str, Any]]],
) -> None:
    uids = sorted({uid for uid, _ in uid_rows})
    fk = f"{table}_uid"
    loc_data: dict[int, dict[str, Any]] = {uid: {} for uid in uids}
    anc_data: dict[int, dict[str, Any]] = {uid: {} for uid in uids}
    loc_names = [n for n, _ in LOCATOR_COLS]
    anc_names = [n for n, _ in ANCHOR_COLS]
    for vals in _select_chunked(conn, f"{table}_locator", fk, [fk, *loc_names], uids):
        target = loc_data[int(vals[0])]
        for name, val in zip(loc_names, vals[1:]):
            if val is not None:
                target[name] = val
    for uid_v, fname, vt, vt_s, vi, vr in _select_chunked(conn, f"{table}_locator_extra", fk, [fk, "field", "val_type", "val_text", "val_int", "val_real"], uids):
        loc_data[int(uid_v)][str(fname)] = _decode_scalar(str(vt), vt_s, vi, vr)
    for vals in _select_chunked(conn, f"{table}_anchor", fk, [fk, *anc_names], uids):
        target = anc_data[int(vals[0])]
        for name, val in zip(anc_names, vals[1:]):
            if val is not None:
                target[name] = val
    for uid_v, fname, vt, vt_s, vi, vr in _select_chunked(conn, f"{table}_anchor_extra", fk, [fk, "field", "val_type", "val_text", "val_int", "val_real"], uids):
        anc_data[int(uid_v)][str(fname)] = _decode_scalar(str(vt), vt_s, vi, vr)
    for uid, row in uid_rows:
        row["locator_json"] = canonical_json(loc_data.get(uid, {}))
        row["anchor_json"] = canonical_json(anc_data.get(uid, {}))


def hydrate(conn: sqlite3.Connection, table: str, uid_rows: Sequence[tuple[int, dict[str, Any]]]) -> None:
    """Rebuilds legacy dict keys (`settings_json`, `attrs_json`, `locator_json`, `anchor_json`) in memory using chunked reads."""
    if not uid_rows or table not in _DETAIL_TABLES:
        return
    if table == "source":
        _hydrate_sources(conn, uid_rows)
    elif table == "node":
        _hydrate_nodes(conn, uid_rows)
    elif table == "edge":
        _hydrate_edges(conn, uid_rows)
    else:
        _hydrate_locator_anchor(conn, table, uid_rows)
