"""The rules for rows that a pack and the rows themselves tell. The store holds most of them too, as constraints of its tables.

Here stands what a store cannot know (`faults_without_sqlite`), the words for the fields of a type (`validate_attrs`) and which types may
stand together (`supported_types`, `joined_types`)."""

from __future__ import annotations

import json
from typing import Any

from kagkit.domain.faults import say
from kagkit.domain.model import (
    INT_COLUMNS,
    REVIEWABLE_TABLES,
    TABLE_SPECS,
    Rows,
)
from kagkit.domain.pack_schema import DATE_RE, FieldSpec, NodeTypeSpec, Pack
from kagkit.domain.row_hash import KEY_SEP, row_key_for_row


def _check_field_value(value: Any, fspec: FieldSpec) -> str | None:
    if value is None:
        return "cannot be null" if fspec.required else None
    ft = fspec.field_type
    if ft == "text":
        return None if isinstance(value, str) else f"expected text, got {type(value).__name__}"
    if ft == "int":
        return (
            None
            if (isinstance(value, int) and not isinstance(value, bool))
            else f"expected int, got {type(value).__name__}"
        )
    if ft == "float":
        return (
            None
            if (isinstance(value, (int, float)) and not isinstance(value, bool))
            else f"expected float, got {type(value).__name__}"
        )
    if ft == "bool":
        return None if isinstance(value, bool) else f"expected bool, got {type(value).__name__}"
    if ft == "date":
        if not isinstance(value, str) or not DATE_RE.match(value):
            return f"expected date YYYY-MM-DD, got {value!r}"
        return None
    return f"unknown field type {ft!r}"


def validate_attrs(node_type: NodeTypeSpec, attrs_json: str) -> list[str]:
    errors: list[str] = []
    try:
        attrs = json.loads(attrs_json or "{}")
    except ValueError as exc:
        return [f"invalid attrs_json: {exc}"]
    if not isinstance(attrs, dict):
        return ["attrs_json must be a JSON object"]

    for key in sorted(attrs):
        if key not in node_type.fields:
            errors.append(f"unknown field {key!r} for node type {node_type.key!r}")

    for fname, fspec in sorted(node_type.fields.items()):
        if fname not in attrs:
            if fspec.required:
                errors.append(f"missing required field {fname!r} for node type {node_type.key!r}")
            continue
        err = _check_field_value(attrs[fname], fspec)
        if err:
            errors.append(f"field {fname!r} on {node_type.key!r}: {err}")
    return errors


def faults_without_sqlite(rows: Rows) -> list[tuple[str, dict[str, Any], str]]:
    """Table, row and sentence of what has to be known before SQLite is asked: a name with '|' makes no row key, and SQLite knows the
    small letters of A to Z only."""
    found = []
    for table, (_, key) in TABLE_SPECS.items():
        names = [c for c in key if c not in ("row_key", *INT_COLUMNS)]  # a row key is taken apart, never made of other names
        found += [(table, row, say("key_form", table, row)) for row in rows.table(table)
                  if any(c in str(row[n]) for n in names for c in (KEY_SEP, "\n", "\r"))]
    return found + [
        ("term", t, say("word_small", "term", t, small=t["term"].lower()))
        for t in rows.table("term") if not t["term"].isascii() and t["term"] != t["term"].lower() and not any(t is row for _, row, _ in found)
    ]


def check_referential_integrity(rows: Rows) -> list[str]:
    """References to nothing, for files that are moved to another format: there is no pack yet whose tables could hold the rows."""
    errors: list[str] = []
    sources = {r["name"] for r in rows.table("source")}
    nodes = {r["id"] for r in rows.table("node")}
    chunks = {r["chunk_id"] for r in rows.table("chunk")}
    concepts = {r["key"] for r in rows.table("concept")}

    for r in rows.table("edge"):
        if r["src"] not in nodes:
            errors.append(f"edge.src missing node {r['src']!r}")
        if r["dst"] not in nodes:
            errors.append(f"edge.dst missing node {r['dst']!r}")
    for r in rows.table("chunk"):
        if r["source"] not in sources:
            errors.append(f"chunk.source missing source {r['source']!r}")
        if r["parent_id"] is not None and r["parent_id"] not in chunks:
            errors.append(f"chunk.parent_id missing chunk {r['parent_id']!r}")
    for r in rows.table("chunk_node"):
        if r["chunk_id"] not in chunks:
            errors.append(f"chunk_node.chunk_id missing chunk {r['chunk_id']!r}")
        if r["node_id"] not in nodes:
            errors.append(f"chunk_node.node_id missing node {r['node_id']!r}")
    for r in rows.table("concept_rel"):
        if r["src"] not in concepts:
            errors.append(f"concept_rel.src missing concept {r['src']!r}")
        if r["dst"] not in concepts:
            errors.append(f"concept_rel.dst missing concept {r['dst']!r}")
    for r in rows.table("term"):
        if r["concept"] not in concepts:
            errors.append(f"term.concept missing concept {r['concept']!r}")
    for r in rows.table("node_concept"):
        if r["node_id"] not in nodes:
            errors.append(f"node_concept.node_id missing node {r['node_id']!r}")
        if r["concept"] not in concepts:
            errors.append(f"node_concept.concept missing concept {r['concept']!r}")

    existing_keys: set[str] = set()
    for t in REVIEWABLE_TABLES:
        for r in rows.table(t):
            existing_keys.add(row_key_for_row(t, r))
    for r in rows.table("evidence"):
        if r["source"] not in sources:
            errors.append(f"evidence.source missing source {r['source']!r}")
        if r["row_key"] not in existing_keys:
            errors.append(f"evidence.row_key missing target {r['row_key']!r}")
    for r in rows.table("review"):
        if r["row_key"] not in existing_keys:
            errors.append(f"review.row_key missing target {r['row_key']!r}")
    return errors


def supported_types(pack: Pack) -> list[tuple[str, str]]:
    """Kind of evidence and type of row that it can support, for the kinds that do not support all."""
    return [(kind, t) for kind, spec in sorted(pack.evidence_kinds.items()) if spec.node_types and "*" not in spec.node_types for t in sorted(set(spec.node_types))]


def joined_types(pack: Pack) -> list[tuple[str, str, str]]:
    """Of several packs read as one: a relation joins certain pairs, not each of its sources with each of its ends."""
    return [(name, a, b) for name, rel in sorted(pack.rels.items()) for a, b in sorted(rel.pairs or ())]
