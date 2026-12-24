"""The rules for rows, as SQLite holds them: tables, foreign keys and triggers made from a pack.

Beside them stands only what SQLite cannot know (`faults_without_sqlite`) and the words for the fields of a type (`validate_attrs`)."""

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
from kagkit.domain.stored_tables import CORE_TABLES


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


_ATTR_KINDS = {"text": ("text",), "int": ("integer",), "float": ("integer", "real"), "bool": ("true", "false"), "date": ("text",)}


def _wrong_attr(fspec: FieldSpec) -> str:
    """The condition under which the value `j` of a field is refused."""
    kinds = (*_ATTR_KINDS.get(fspec.field_type, ()), *(() if fspec.required else ("null",)))
    wrong = f"j.type NOT IN ({', '.join(map(_sql_quote, kinds))})"
    if fspec.field_type == "date":  # GLOB reads a text only up to a NUL
        wrong += " OR (j.type = 'text' AND (j.value NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' OR instr(j.value, char(0)) > 0))"
    return wrong


def _node_attrs_triggers(pack: Pack, timing: str) -> list[str]:
    """What is no JSON is left to the CHECK of the column. Fields are compared by name, never by a path: a name may hold a dot or a quote."""
    stmts: list[str] = []
    for number, (tkey, tspec) in enumerate(sorted(pack.node_types.items()), 1):
        known = "".join(f" WHEN {_sql_quote(name)} THEN {_wrong_attr(fspec)}" for name, fspec in sorted(tspec.fields.items()))
        body = f"SELECT RAISE(ABORT, 'attrs') FROM json_each(NEW.attrs_json) j WHERE {f'CASE j.key{known} ELSE 1 END' if known else '1'};"
        if needed := sorted(name for name, fspec in tspec.fields.items() if fspec.required):
            body += (
                f"\n  SELECT RAISE(ABORT, 'attrs') WHERE (SELECT count(DISTINCT key) FROM json_each(NEW.attrs_json)"
                f" WHERE key IN ({', '.join(map(_sql_quote, needed))})) < {len(needed)};"
            )
        stmts.append(
            f"CREATE TRIGGER trg_node_attrs_{number}_{timing.lower()}\n"
            f"BEFORE {timing} ON node\n"
            f"WHEN NEW.type = {_sql_quote(tkey)} AND json_valid(NEW.attrs_json)\n"
            f"BEGIN\n  {body}\nEND"
        )
    return stmts


def _edge_endpoint_triggers(timing: str) -> str:
    """A row or a relation that is not there is no matter of types: the foreign keys tell that. A row of an unknown type can be no end."""
    def ends(column: str, listed: str, rule: str) -> str:
        return (
            f"  SELECT RAISE(ABORT, '{rule}') FROM node n, vocab_rel r\n"
            f"  WHERE n.uid = NEW.{column} AND r.key = NEW.rel\n"
            f"    AND NOT EXISTS (SELECT 1 FROM json_each(r.{listed}) j WHERE j.value = n.type);\n"
        )
    return (
        f"CREATE TRIGGER trg_edge_endpoints_{timing.lower()}\nBEFORE {timing} ON edge_row\nBEGIN\n"
        + ends("src", "src_types_json", "start_type") + ends("dst", "dst_types_json", "end_type") + "END"
    )


def _evidence_ddl(pack: Pack) -> list[str]:
    """Which types of rows a kind of evidence can support, for the kinds that do not support all."""
    pairs = [(k, t) for k, spec in sorted(pack.evidence_kinds.items()) if spec.node_types and "*" not in spec.node_types for t in sorted(set(spec.node_types))]
    if not pairs:
        return []
    listed = ", ".join(f"({_sql_quote(k)}, {_sql_quote(t)})" for k, t in pairs)
    return [
        "CREATE TABLE vocab_evidence_type (kind TEXT, node_type TEXT, PRIMARY KEY (kind, node_type)) STRICT, WITHOUT ROWID",
        f"INSERT INTO vocab_evidence_type VALUES {listed}",
        *(f"CREATE TRIGGER trg_evidence_type_{timing.lower()} BEFORE {timing} ON evidence_row\n"
        "WHEN EXISTS (SELECT 1 FROM vocab_evidence_type WHERE kind = NEW.kind)\nBEGIN\n"
        "  SELECT RAISE(ABORT, 'evidence_kind') FROM node n WHERE n.uid = NEW.item\n"
        "    AND NOT EXISTS (SELECT 1 FROM vocab_evidence_type WHERE kind = NEW.kind AND node_type = n.type);\nEND"
          for timing in ("INSERT", "UPDATE")),
    ]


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
            f"CREATE TRIGGER trg_edge_pair_{timing.lower()}\nBEFORE {timing} ON edge_row\n"
            f"WHEN EXISTS (SELECT 1 FROM vocab_rel_pair WHERE rel = NEW.rel)\n"
            f"  AND EXISTS (SELECT 1 FROM node WHERE uid = NEW.src) AND EXISTS (SELECT 1 FROM node WHERE uid = NEW.dst)\nBEGIN\n"
            f"  SELECT RAISE(ABORT, 'pair_type')\n"
            f"  WHERE NOT EXISTS (\n"
            f"    SELECT 1 FROM node a, node b, vocab_rel_pair p\n"
            f"    WHERE a.uid = NEW.src AND b.uid = NEW.dst AND p.rel = NEW.rel AND p.src = a.type AND p.dst = b.type\n"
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
            fields_json TEXT NOT NULL CHECK (json_valid(fields_json)),
            original TEXT NOT NULL CHECK (original IN ('keep', 'follow'))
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
        *CORE_TABLES,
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
        "CREATE INDEX node_by_type ON node (type, confidence)",
        "CREATE INDEX node_by_label ON node (label)",
        "CREATE INDEX concept_by_phrase ON concept (phrase)",
        # The primary key serves lookups by passage; this one serves lookups by row.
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
        "CREATE INDEX concept_name_by_length ON concept_name (length(name))",
        "CREATE UNIQUE INDEX document_by_path ON document (path)",
        "CREATE UNIQUE INDEX known_word_by_word ON known_word (word)",
        # Holds a line only inside the transaction that brings the database up to the files: the files may take a review back, nobody else.
        "CREATE TABLE syncing (n INTEGER PRIMARY KEY) STRICT",
        """CREATE TRIGGER trg_review_no_update
        BEFORE UPDATE ON review_row WHEN NOT EXISTS (SELECT 1 FROM syncing)
        BEGIN
          SELECT RAISE(ABORT, 'review_stays');
        END""",
        """CREATE TRIGGER trg_review_no_delete
        BEFORE DELETE ON review_row WHEN NOT EXISTS (SELECT 1 FROM syncing)
        BEGIN
          SELECT RAISE(ABORT, 'review_stays');
        END""",
        _edge_endpoint_triggers("INSERT"),
        _edge_endpoint_triggers("UPDATE"),
    ]
    stmts.extend(_node_attrs_triggers(pack, "INSERT"))
    stmts.extend(_node_attrs_triggers(pack, "UPDATE"))
    stmts += _pair_ddl(pack)
    stmts += _evidence_ddl(pack)
    return stmts
