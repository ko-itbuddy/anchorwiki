"""The rules for rows that a pack and the rows themselves tell. The store holds most of them too, as constraints of its tables.

Here stand the words for the fields of a type (`validate_attrs`) and which types may stand together (`supported_types`, `joined_types`)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from gungye_wiki.domain.model import (
    REVIEWABLE_TABLES,
    Rows,
)
from gungye_wiki.domain.pack_schema import DATE_RE, FieldSpec, NodeTypeSpec, Pack, RelSpec
from gungye_wiki.domain.row_hash import row_key_for_row


TOO_LARGE = "does not fit in 64 bits"


def too_large(value: object) -> bool:
    """A column of numbers holds 64 bits."""
    return isinstance(value, int) and not -(2**63) <= value < 2**63


def holds_too_large(value: object) -> bool:
    """The same for a value of JSON with all that lies in it."""
    if isinstance(value, (dict, list)):
        return any(map(holds_too_large, value.values() if isinstance(value, dict) else value))
    return too_large(value)


def _check_field_value(value: Any, fspec: FieldSpec) -> str | None:
    if value is None:
        return "cannot be null" if fspec.required else None
    ft = fspec.field_type
    if ft in ("int", "float") and too_large(value):
        return TOO_LARGE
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
    return _field_errors(f"node type {node_type.key!r}", repr(node_type.key), node_type.fields, attrs_json)


def validate_values(rel: RelSpec, attrs_json: str) -> list[str]:
    """The same for what a relation says beside its ends."""
    said = _field_errors(f"relation {rel.key!r}", repr(rel.key), rel.fields, attrs_json)
    there = ", ".join(sorted(rel.fields)) or "none, a pack declares them as `fields` of the relation"
    return [*said, f"there are: {there}"] if any(error.startswith("unknown") for error in said) else said


def _field_errors(whose: str, name: str, fields: Mapping[str, FieldSpec], attrs_json: str) -> list[str]:
    errors: list[str] = []
    try:
        attrs = json.loads(attrs_json or "{}")
    except ValueError as exc:
        return [f"invalid attrs_json: {exc}"]
    if not isinstance(attrs, dict):
        return ["attrs_json must be a JSON object"]

    for key in sorted(attrs):
        if key not in fields:
            errors.append(f"unknown field {key!r} for {whose}")

    for fname, fspec in sorted(fields.items()):
        if fname not in attrs:
            if fspec.required:
                errors.append(f"missing required field {fname!r} for {whose}")
            continue
        err = _check_field_value(attrs[fname], fspec)
        if err:
            errors.append(f"field {fname!r} on {name}: {err}")
    return errors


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
