"""Pure pack-driven row validator and SQLite DDL generator.

Both the SQLite adapter (via generated DDL/triggers) and any custom
KnowledgeStore adapter (via validate_rows / validate_single_row) enforce the
exact same pack rules.
"""

from __future__ import annotations

import json
import re
from typing import Any

from kagkit.domain.model import (
    CONFIDENCE_VALUES,
    ORIGIN_VALUES,
    REVIEWABLE_TABLES,
    TABLE_SPECS,
    TOOL_CHECKED,
    VERDICT_VALUES,
    Rows,
    row_pk_tuple,
)
from kagkit.domain.pack_schema import DATE_RE, FieldSpec, NodeTypeSpec, Pack
from kagkit.domain.row_hash import KEY_SEP, parse_row_key, row_key_for_row


def _sql_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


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


def _validate_pk_chars(table: str, row: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    _, pk_cols = TABLE_SPECS[table]
    for col in pk_cols:
        val = str(row[col])
        if "\n" in val or "\r" in val:
            errors.append(f"{table}.{col} cannot contain newline: {val!r}")
        elif col != "row_key" and KEY_SEP in val:
            errors.append(f"{table}.{col} cannot contain '|' or newline: {val!r}")
    return errors


class _Lookup:
    """Referenced rows by key, built once for a whole validation pass."""

    def __init__(self, rows: Rows) -> None:
        self.node_by_id = {n["id"]: n for n in rows.table("node")}
        self.source_by_name = {s["name"]: s for s in rows.table("source")}
        self.chunk_by_id = {c["chunk_id"]: c for c in rows.table("chunk")}
        self.concept_by_key = {c["key"]: c for c in rows.table("concept")}
        self.reviewable = {
            (table, row_pk_tuple(table, r)): r for table in REVIEWABLE_TABLES for r in rows.table(table)
        }


def validate_single_row(
    table: str, row: dict[str, Any], pack: Pack, rows: Rows, lookup: _Lookup | None = None
) -> list[str]:
    """Validate one row in the context of `rows` and `pack`."""
    errors: list[str] = []
    if table not in TABLE_SPECS:
        return [f"unknown table {table!r}"]
    errors.extend(_validate_pk_chars(table, row))

    if table == "source":
        if row["kind"] not in pack.evidence_kinds:
            errors.append(f"source {row['name']!r}: unknown kind {row['kind']!r}")
        return errors

    lookup = lookup or _Lookup(rows)
    node_by_id = lookup.node_by_id
    source_by_name = lookup.source_by_name
    chunk_by_id = lookup.chunk_by_id
    concept_by_key = lookup.concept_by_key

    if row.get("confidence") == TOOL_CHECKED and row.get("origin") != "extract":
        errors.append(f"{row_key_for_row(table, row)}: only a tool row can be {TOOL_CHECKED!r}")

    if table == "node":
        ntype = pack.node_types.get(row["type"])
        if ntype is None:
            errors.append(f"node {row['id']!r}: unknown type {row['type']!r}; this pack has {', '.join(sorted(pack.node_types))}")
        else:
            for e in validate_attrs(ntype, row["attrs_json"]):
                errors.append(f"node {row['id']!r}: {e}")
        if row["origin"] not in ORIGIN_VALUES:
            errors.append(f"node {row['id']!r}: invalid origin {row['origin']!r}")
        if row["confidence"] not in CONFIDENCE_VALUES:
            errors.append(f"node {row['id']!r}: invalid confidence {row['confidence']!r}")

    elif table == "edge":
        if row["src"] == row["dst"]:
            errors.append(f"edge {row['src']}->{row['dst']}: self-loop not allowed")
        rspec = pack.rels.get(row["rel"])
        if rspec is None:
            errors.append(f"edge {row['src']}-{row['rel']}->{row['dst']}: unknown relation")
        src_node = node_by_id.get(row["src"])
        dst_node = node_by_id.get(row["dst"])
        if src_node is None:
            errors.append(f"edge src {row['src']!r} not found in node")
        elif rspec is not None and src_node["type"] not in rspec.src:
            errors.append(
                f"edge rel {row['rel']!r}: src type {src_node['type']!r} not in {list(rspec.src)}"
            )
        if dst_node is None:
            errors.append(f"edge dst {row['dst']!r} not found in node")
        elif rspec is not None and dst_node["type"] not in rspec.dst:
            errors.append(
                f"edge rel {row['rel']!r}: dst type {dst_node['type']!r} not in {list(rspec.dst)}"
            )
        elif rspec is not None and src_node is not None and src_node["type"] in rspec.src and not rspec.allows(src_node["type"], dst_node["type"]):
            errors.append(f"edge rel {row['rel']!r}: no pack joins {src_node['type']!r} -> {dst_node['type']!r} with it")
        if row["origin"] not in ORIGIN_VALUES:
            errors.append(f"edge invalid origin {row['origin']!r}")
        if row["confidence"] not in CONFIDENCE_VALUES:
            errors.append(f"edge invalid confidence {row['confidence']!r}")

    elif table == "evidence":
        ev_spec = pack.evidence_kinds.get(row["kind"])
        if ev_spec is None:
            errors.append(f"evidence {row['row_key']}#{row['seq']}: unknown kind {row['kind']!r}")
        if row["source"] not in source_by_name:
            errors.append(f"evidence {row['row_key']}#{row['seq']}: unknown source {row['source']!r}")
        if int(row["seq"]) < 1:
            errors.append(f"evidence {row['row_key']}#{row['seq']}: seq must be >= 1")
        try:
            target_table, pk_parts = parse_row_key(row["row_key"])
            if target_table not in REVIEWABLE_TABLES:
                errors.append(f"evidence row_key table {target_table!r} is not reviewable")
            else:
                target_row = lookup.reviewable.get((target_table, tuple(pk_parts)))
                if target_row is None:
                    errors.append(f"evidence row_key {row['row_key']!r} does not exist")
                elif target_table == "node" and ev_spec is not None and ev_spec.node_types:
                    if "*" not in ev_spec.node_types and target_row["type"] not in ev_spec.node_types:
                        errors.append(
                            f"evidence kind {row['kind']!r} not allowed for node type {target_row['type']!r}"
                        )
        except ValueError as exc:
            errors.append(f"evidence row_key invalid: {exc}")

    elif table == "chunk":
        if row["source"] not in source_by_name:
            errors.append(f"chunk {row['chunk_id']!r}: unknown source {row['source']!r}")
        if row["parent_id"] is not None and row["parent_id"] not in chunk_by_id:
            errors.append(f"chunk {row['chunk_id']!r}: dangling parent_id {row['parent_id']!r}")

    elif table == "chunk_node":
        if row["chunk_id"] not in chunk_by_id:
            errors.append(f"chunk_node: dangling chunk_id {row['chunk_id']!r}")
        if row["node_id"] not in node_by_id:
            errors.append(f"chunk_node: dangling node_id {row['node_id']!r}")
        if row["origin"] not in ORIGIN_VALUES:
            errors.append(f"chunk_node: invalid origin {row['origin']!r}")
        if row["confidence"] not in CONFIDENCE_VALUES:
            errors.append(f"chunk_node: invalid confidence {row['confidence']!r}")

    elif table == "concept":
        if not row["key"].strip():
            errors.append("concept.key cannot be empty")
        if row["confidence"] not in CONFIDENCE_VALUES:
            errors.append(f"concept {row['key']!r}: invalid confidence {row['confidence']!r}")

    elif table == "concept_rel":
        if row["src"] not in concept_by_key:
            errors.append(f"concept_rel: dangling src {row['src']!r}")
        if row["dst"] not in concept_by_key:
            errors.append(f"concept_rel: dangling dst {row['dst']!r}")
        if row["rel"] not in pack.all_concept_rels():
            errors.append(f"concept_rel: unknown rel {row['rel']!r}")
        if row["confidence"] not in CONFIDENCE_VALUES:
            errors.append(f"concept_rel: invalid confidence {row['confidence']!r}")

    elif table == "term":
        if row["term"] != row["term"].lower():
            errors.append(f"term {row['term']!r} must be lowercased")
        if row["concept"] not in concept_by_key:
            errors.append(f"term {row['term']!r}: dangling concept {row['concept']!r}")
        if row["origin"] not in ORIGIN_VALUES:
            errors.append(f"term {row['term']!r}: invalid origin {row['origin']!r}")
        if row["confidence"] not in CONFIDENCE_VALUES:
            errors.append(f"term {row['term']!r}: invalid confidence {row['confidence']!r}")

    elif table == "node_concept":
        if row["node_id"] not in node_by_id:
            errors.append(f"node_concept: dangling node_id {row['node_id']!r}")
        if row["concept"] not in concept_by_key:
            errors.append(f"node_concept: dangling concept {row['concept']!r}")
        if row["confidence"] not in CONFIDENCE_VALUES:
            errors.append(f"node_concept: invalid confidence {row['confidence']!r}")

    elif table == "review":
        rnd = int(row["round"])
        if rnd < 1:
            errors.append(f"review {row['row_key']} round {rnd}: must be >= 1")
        if row["verdict"] not in VERDICT_VALUES:
            errors.append(f"review {row['row_key']}#{rnd}: invalid verdict {row['verdict']!r}")
        if not re.match(r"^[0-9a-f]{64}$", str(row["row_sha256"])):
            errors.append(f"review {row['row_key']}#{rnd}: invalid sha256")
        try:
            target_table, pk_parts = parse_row_key(row["row_key"])
            if target_table not in REVIEWABLE_TABLES:
                errors.append(f"review row_key table {target_table!r} is not reviewable")
            elif (target_table, tuple(pk_parts)) not in lookup.reviewable:
                errors.append(f"review row_key {row['row_key']!r} does not exist")
        except ValueError as exc:
            errors.append(f"review row_key invalid: {exc}")

    return errors


def validate_touched(rows: Rows, pack: Pack, touched: list[tuple[str, tuple[Any, ...]]]) -> list[str]:
    """Validate only the named rows, each against everything in `rows`."""
    lookup = _Lookup(rows)
    index = {t: {row_pk_tuple(t, r): r for r in rows.table(t)} for t in {t for t, _ in touched}}
    errors: list[str] = []
    for table, pk in touched:
        if pk in index[table]:
            errors.extend(validate_single_row(table, index[table][pk], pack, rows, lookup))
    return errors


def validate_rows(rows: Rows, pack: Pack) -> list[str]:
    """Validate every row against `pack` and referential integrity rules."""
    errors: list[str] = []
    lookup = _Lookup(rows)
    for table in (
        "source",
        "node",
        "edge",
        "chunk",
        "chunk_node",
        "concept",
        "concept_rel",
        "term",
        "node_concept",
        "evidence",
        "review",
    ):
        for row in rows.table(table):
            errors.extend(validate_single_row(table, row, pack, rows, lookup))
    return errors


def check_referential_integrity(rows: Rows) -> list[str]:
    """Standalone FK check (C6) across all tables including polymorphic row_keys."""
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


def _field_type_sql_check(col_expr: str, fspec: FieldSpec) -> str:
    ft = fspec.field_type
    if ft == "text":
        type_ok = f"json_type({col_expr}) = 'text'"
    elif ft == "int":
        type_ok = f"json_type({col_expr}) = 'integer'"
    elif ft == "float":
        type_ok = f"json_type({col_expr}) IN ('integer', 'real')"
    elif ft == "bool":
        type_ok = f"json_type({col_expr}) IN ('true', 'false')"
    elif ft == "date":
        type_ok = (
            f"json_type({col_expr}) = 'text' AND "
            f"json_extract({col_expr}, '$') GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'"
        )
    else:
        type_ok = "0"
    if fspec.required:
        return f"({col_expr} IS NOT NULL AND {type_ok})"
    return f"({col_expr} IS NULL OR json_type({col_expr}) = 'null' OR ({type_ok}))"


def _node_attrs_triggers(pack: Pack, timing: str) -> list[str]:
    stmts: list[str] = []
    for tkey, tspec in sorted(pack.node_types.items()):
        allowed_keys = ", ".join(_sql_quote(k) for k in sorted(tspec.fields))
        unknown_check = (
            f"SELECT RAISE(ABORT, 'unknown field in attrs_json for type {tkey}') "
            f"WHERE EXISTS (SELECT 1 FROM json_each(NEW.attrs_json) "
            f"WHERE key NOT IN ({allowed_keys}));"
            if allowed_keys
            else f"SELECT RAISE(ABORT, 'unknown field in attrs_json for type {tkey}') "
            f"WHERE EXISTS (SELECT 1 FROM json_each(NEW.attrs_json));"
        )
        field_checks: list[str] = []
        for fname, fspec in sorted(tspec.fields.items()):
            path = _sql_quote(f"$.{fname}")
            if fspec.required:
                field_checks.append(
                    f"SELECT RAISE(ABORT, 'missing required field {fname} on {tkey}') "
                    f"WHERE json_type(NEW.attrs_json, {path}) IS NULL "
                    f"OR json_type(NEW.attrs_json, {path}) = 'null';"
                )
            ft = fspec.field_type
            if ft == "text":
                bad = f"json_type(NEW.attrs_json, {path}) NOT IN ('text', 'null')"
            elif ft == "int":
                bad = f"json_type(NEW.attrs_json, {path}) NOT IN ('integer', 'null')"
            elif ft == "float":
                bad = f"json_type(NEW.attrs_json, {path}) NOT IN ('integer', 'real', 'null')"
            elif ft == "bool":
                bad = f"json_type(NEW.attrs_json, {path}) NOT IN ('true', 'false', 'null')"
            elif ft == "date":
                bad = (
                    f"(json_type(NEW.attrs_json, {path}) != 'null' AND "
                    f"(json_type(NEW.attrs_json, {path}) != 'text' OR "
                    f"json_extract(NEW.attrs_json, {path}) NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'))"
                )
            else:
                bad = "1"
            field_checks.append(
                f"SELECT RAISE(ABORT, 'invalid type for field {fname} on {tkey}') "
                f"WHERE json_type(NEW.attrs_json, {path}) IS NOT NULL AND {bad};"
            )
        safe_name = re.sub(r"[^a-zA-Z0-9_]", "_", tkey)
        body = "\n  ".join([unknown_check] + field_checks)
        stmts.append(
            f"CREATE TRIGGER trg_node_attrs_{safe_name}_{timing.lower()}\n"
            f"BEFORE {timing} ON node\n"
            f"WHEN NEW.type = {_sql_quote(tkey)}\n"
            f"BEGIN\n  {body}\nEND"
        )
    return stmts


def _edge_endpoint_triggers(timing: str) -> str:
    return (
        f"CREATE TRIGGER trg_edge_endpoints_{timing.lower()}\n"
        f"BEFORE {timing} ON edge\n"
        f"BEGIN\n"
        f"  SELECT RAISE(ABORT, 'edge src type not allowed by vocab_rel')\n"
        f"  WHERE NOT EXISTS (\n"
        f"    SELECT 1 FROM node n, vocab_rel r, json_each(r.src_types_json) j\n"
        f"    WHERE n.id = NEW.src AND r.key = NEW.rel AND j.value = n.type\n"
        f"  );\n"
        f"  SELECT RAISE(ABORT, 'edge dst type not allowed by vocab_rel')\n"
        f"  WHERE NOT EXISTS (\n"
        f"    SELECT 1 FROM node n, vocab_rel r, json_each(r.dst_types_json) j\n"
        f"    WHERE n.id = NEW.dst AND r.key = NEW.rel AND j.value = n.type\n"
        f"  );\n"
        f"END"
    )


def _pair_ddl(pack: Pack) -> list[str]:
    """Of several packs read as one: a relation joins certain pairs, not each of its sources with each of its ends."""
    pairs = [(name, a, b) for name, rel in sorted(pack.rels.items()) for a, b in sorted(rel.pairs or ())]
    if not pairs:
        return []
    listed = ", ".join(f"({', '.join(map(_sql_quote, pair))})" for pair in pairs)
    return [
        "CREATE TABLE vocab_rel_pair (rel TEXT, src TEXT, dst TEXT, PRIMARY KEY (rel, src, dst)) STRICT, WITHOUT ROWID",
        f"INSERT INTO vocab_rel_pair VALUES {listed}",
        *(
            f"CREATE TRIGGER trg_edge_pair_{timing.lower()}\nBEFORE {timing} ON edge\n"
            f"WHEN EXISTS (SELECT 1 FROM vocab_rel_pair WHERE rel = NEW.rel)\nBEGIN\n"
            f"  SELECT RAISE(ABORT, 'edge joins two types that no pack joins with this relation')\n"
            f"  WHERE NOT EXISTS (\n"
            f"    SELECT 1 FROM node a, node b, vocab_rel_pair p\n"
            f"    WHERE a.id = NEW.src AND b.id = NEW.dst AND p.rel = NEW.rel AND p.src = a.type AND p.dst = b.type\n"
            f"  );\nEND"
            for timing in ("INSERT", "UPDATE")
        ),
    ]


def generate_sqlite_ddl(pack: Pack) -> list[str]:
    """Generate STRICT, WITHOUT ROWID SQLite DDL + triggers from `pack`."""
    stmts: list[str] = [
        """CREATE TABLE vocab_node_type (
            key TEXT PRIMARY KEY,
            label_ko TEXT NOT NULL,
            fields_json TEXT NOT NULL CHECK (json_valid(fields_json))
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE vocab_rel (
            key TEXT PRIMARY KEY,
            label_ko TEXT NOT NULL,
            src_types_json TEXT NOT NULL CHECK (json_valid(src_types_json)),
            dst_types_json TEXT NOT NULL CHECK (json_valid(dst_types_json))
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE vocab_concept_rel (
            key TEXT PRIMARY KEY
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE vocab_evidence_kind (
            key TEXT PRIMARY KEY,
            adapter TEXT NOT NULL,
            locator_schema_json TEXT NOT NULL CHECK (json_valid(locator_schema_json))
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE vocab_confidence (
            key TEXT PRIMARY KEY
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE vocab_origin (
            key TEXT PRIMARY KEY
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE vocab_verdict (
            key TEXT PRIMARY KEY
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE source (
            name TEXT PRIMARY KEY,
            kind TEXT NOT NULL REFERENCES vocab_evidence_kind(key),
            location TEXT NOT NULL,
            main_branch TEXT,
            settings_json TEXT NOT NULL CHECK (json_valid(settings_json))
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE node (
            id TEXT PRIMARY KEY,
            type TEXT NOT NULL REFERENCES vocab_node_type(key),
            label TEXT NOT NULL,
            summary TEXT NOT NULL,
            attrs_json TEXT NOT NULL CHECK (json_valid(attrs_json) AND json_type(attrs_json) = 'object'),
            origin TEXT NOT NULL REFERENCES vocab_origin(key),
            confidence TEXT NOT NULL REFERENCES vocab_confidence(key)
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE edge (
            src TEXT NOT NULL REFERENCES node(id),
            rel TEXT NOT NULL REFERENCES vocab_rel(key),
            dst TEXT NOT NULL REFERENCES node(id),
            origin TEXT NOT NULL REFERENCES vocab_origin(key),
            confidence TEXT NOT NULL REFERENCES vocab_confidence(key),
            PRIMARY KEY (src, rel, dst),
            CHECK (src <> dst)
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE evidence (
            row_key TEXT NOT NULL,
            seq INTEGER NOT NULL CHECK (seq >= 1),
            kind TEXT NOT NULL REFERENCES vocab_evidence_kind(key),
            source TEXT NOT NULL REFERENCES source(name),
            locator_json TEXT NOT NULL CHECK (json_valid(locator_json)),
            anchor_json TEXT NOT NULL CHECK (json_valid(anchor_json)),
            PRIMARY KEY (row_key, seq)
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE chunk (
            chunk_id TEXT PRIMARY KEY,
            source TEXT NOT NULL REFERENCES source(name),
            locator_json TEXT NOT NULL CHECK (json_valid(locator_json)),
            anchor_json TEXT NOT NULL CHECK (json_valid(anchor_json)),
            parent_id TEXT REFERENCES chunk(chunk_id),
            text TEXT NOT NULL
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE chunk_node (
            chunk_id TEXT NOT NULL REFERENCES chunk(chunk_id),
            node_id TEXT NOT NULL REFERENCES node(id),
            origin TEXT NOT NULL REFERENCES vocab_origin(key),
            confidence TEXT NOT NULL REFERENCES vocab_confidence(key),
            PRIMARY KEY (chunk_id, node_id)
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE concept (
            key TEXT PRIMARY KEY,
            phrase TEXT NOT NULL,
            confidence TEXT NOT NULL REFERENCES vocab_confidence(key)
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE concept_rel (
            src TEXT NOT NULL REFERENCES concept(key),
            rel TEXT NOT NULL REFERENCES vocab_concept_rel(key),
            dst TEXT NOT NULL REFERENCES concept(key),
            evidence TEXT NOT NULL,
            confidence TEXT NOT NULL REFERENCES vocab_confidence(key),
            PRIMARY KEY (src, rel, dst)
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE term (
            term TEXT NOT NULL CHECK (term = lower(term)),
            concept TEXT NOT NULL REFERENCES concept(key),
            origin TEXT NOT NULL REFERENCES vocab_origin(key),
            evidence TEXT NOT NULL,
            confidence TEXT NOT NULL REFERENCES vocab_confidence(key),
            PRIMARY KEY (term, concept)
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE node_concept (
            node_id TEXT NOT NULL REFERENCES node(id),
            concept TEXT NOT NULL REFERENCES concept(key),
            evidence TEXT NOT NULL,
            confidence TEXT NOT NULL REFERENCES vocab_confidence(key),
            PRIMARY KEY (node_id, concept)
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE review (
            row_key TEXT NOT NULL,
            round INTEGER NOT NULL CHECK (round >= 1),
            verdict TEXT NOT NULL REFERENCES vocab_verdict(key),
            row_sha256 TEXT NOT NULL,
            reason TEXT NOT NULL,
            reviewer_checklist_version TEXT NOT NULL,
            reviewed_at TEXT NOT NULL,
            PRIMARY KEY (row_key, round)
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE schema_migration (
            version TEXT PRIMARY KEY,
            pack TEXT NOT NULL,
            applied_at TEXT NOT NULL,
            sha256 TEXT NOT NULL
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE build_info (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE term_rule (
            term TEXT NOT NULL,
            node_id TEXT NOT NULL,
            rule_kind TEXT NOT NULL,
            PRIMARY KEY (term, node_id, rule_kind)
        ) WITHOUT ROWID, STRICT""",
        # What a search filters by: one row for each attribute that has a value. A field has one kind among the types asked for.
        """CREATE TABLE node_attr (
            field TEXT NOT NULL,
            node_id TEXT NOT NULL,
            val ANY NOT NULL,
            PRIMARY KEY (field, node_id)
        ) WITHOUT ROWID, STRICT""",
        "CREATE INDEX node_attr_by_val ON node_attr (field, val)",
        """CREATE TABLE node_source (
            source TEXT NOT NULL,
            node_id TEXT NOT NULL,
            PRIMARY KEY (source, node_id)
        ) WITHOUT ROWID, STRICT""",
        # The latest review that counts; `person` is a pass that a person gave. Without a row: not reviewed.
        """CREATE TABLE node_review (
            node_id TEXT PRIMARY KEY,
            verdict TEXT NOT NULL
        ) WITHOUT ROWID, STRICT""",
        "CREATE INDEX node_review_by_verdict ON node_review (verdict)",
        # The rows that can be members of a calculated group, filled when groups are stored. A row that review refuted is in none
        # of them, so every number that comes from here is one of rows that may be shown.
        """CREATE TABLE group_row (
            no INTEGER PRIMARY KEY,
            id TEXT NOT NULL UNIQUE,
            words INTEGER NOT NULL
        ) STRICT""",
        """CREATE TABLE group_word (
            word TEXT NOT NULL,
            no INTEGER NOT NULL,
            PRIMARY KEY (word, no)
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE group_member (
            grp TEXT NOT NULL,
            no INTEGER NOT NULL,
            PRIMARY KEY (grp, no)
        ) WITHOUT ROWID, STRICT""",
        "CREATE INDEX group_member_by_row ON group_member (no, grp)",
        """CREATE TABLE group_size (
            grp TEXT PRIMARY KEY,
            members INTEGER NOT NULL
        ) WITHOUT ROWID, STRICT""",
        """CREATE TABLE chunk_node_rule (
            chunk_id TEXT NOT NULL,
            node_id TEXT NOT NULL,
            matched_literal TEXT NOT NULL,
            PRIMARY KEY (chunk_id, node_id)
        ) WITHOUT ROWID, STRICT""",
        # The primary key serves lookups by `src`; this one serves lookups by `dst`.
        "CREATE INDEX edge_by_dst ON edge (dst, rel)",
        "CREATE INDEX node_by_type ON node (type, confidence)",
        "CREATE INDEX chunk_by_doc ON chunk (source, json_extract(locator_json, '$.doc_id'))",
        # The primary keys serve lookups by passage; these serve lookups by row.
        "CREATE INDEX chunk_node_by_node ON chunk_node (node_id, chunk_id)",
        "CREATE INDEX chunk_node_rule_by_node ON chunk_node_rule (node_id, chunk_id)",
        # By what a row can be called (`keys_of_row`), in small letters as Python makes them.
        """CREATE TABLE node_name (
            name TEXT NOT NULL,
            node_id TEXT NOT NULL,
            PRIMARY KEY (name, node_id)
        ) WITHOUT ROWID, STRICT""",
        # How a concept can be named, written as a question is compared with it: without spaces, signs or capitals.
        """CREATE TABLE concept_name (
            name TEXT NOT NULL,
            concept TEXT NOT NULL,
            PRIMARY KEY (name, concept)
        ) WITHOUT ROWID, STRICT""",
        "CREATE INDEX term_by_concept ON term (concept)",
        "CREATE INDEX concept_rel_by_dst ON concept_rel (dst)",
        "CREATE INDEX node_concept_by_concept ON node_concept (concept)",
        # Every word a question could name, and its letter pairs: what looks like a misspelt word is found by the pairs they share.
        """CREATE TABLE known_word (
            no INTEGER PRIMARY KEY,
            word TEXT NOT NULL,
            pairs INTEGER NOT NULL
        ) STRICT""",
        """CREATE TABLE word_pair (
            pair TEXT NOT NULL,
            no INTEGER NOT NULL,
            PRIMARY KEY (pair, no)
        ) WITHOUT ROWID, STRICT""",
        # The search indexes hold no text (`content = ''`): `*_fts_key` maps their row numbers to ids.
        """CREATE TABLE node_fts_key (
            docid INTEGER PRIMARY KEY,
            id TEXT NOT NULL
        ) STRICT""",
        "CREATE INDEX node_fts_key_by_id ON node_fts_key (id)",
        """CREATE TABLE chunk_fts_key (
            docid INTEGER PRIMARY KEY,
            chunk_id TEXT NOT NULL,
            document INTEGER NOT NULL
        ) STRICT""",
        "CREATE INDEX chunk_fts_key_by_id ON chunk_fts_key (chunk_id)",
        "CREATE INDEX chunk_fts_key_by_document ON chunk_fts_key (document)",
        # The paths of documents, and every letter and pair of letters in them (small): a name is looked for inside a path too.
        """CREATE TABLE document (
            no INTEGER PRIMARY KEY,
            path TEXT NOT NULL
        ) STRICT""",
        """CREATE TABLE document_letters (
            letters TEXT NOT NULL,
            document INTEGER NOT NULL,
            PRIMARY KEY (letters, document)
        ) WITHOUT ROWID, STRICT""",
        """CREATE VIRTUAL TABLE node_fts USING fts5(
            id_tokens,
            label,
            summary,
            words,
            content = '',
            tokenize = 'unicode61'
        )""",
        # Everyday words that nobody has reviewed; its row numbers are those of node_fts.
        """CREATE VIRTUAL TABLE said_fts USING fts5(
            words,
            content = '',
            tokenize = 'unicode61'
        )""",
        """CREATE VIRTUAL TABLE chunk_fts USING fts5(
            title,
            body,
            content = '',
            tokenize = 'unicode61'
        )""",
        """CREATE TRIGGER trg_review_no_update
        BEFORE UPDATE ON review
        BEGIN
          SELECT RAISE(ABORT, 'review table is append-only');
        END""",
        """CREATE TRIGGER trg_review_no_delete
        BEFORE DELETE ON review
        BEGIN
          SELECT RAISE(ABORT, 'review table is append-only');
        END""",
        _edge_endpoint_triggers("INSERT"),
        _edge_endpoint_triggers("UPDATE"),
    ]
    stmts.extend(_node_attrs_triggers(pack, "INSERT"))
    stmts.extend(_node_attrs_triggers(pack, "UPDATE"))
    stmts += _pair_ddl(pack)
    return stmts
