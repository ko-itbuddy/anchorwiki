"""The tables of the store in SQLite: what is stored, what a build makes of it, and the constraints and triggers that hold the rules."""

from __future__ import annotations

from kagkit.domain.pack_schema import FieldSpec, Pack
from kagkit.domain.validator import joined_types, supported_types

_BLANK = ", ".join(str(n) for n in range(0x3001) if chr(n).isspace())  # what `str.strip` takes away; `trim` alone knows the space only


def _named(table: str, name: str, more: str = "") -> list[str]:
    """The triggers that keep `item` in step with a table: every row that can be reviewed or has times stands in `item` under its number."""
    return [
        f"CREATE TRIGGER {table}_item AFTER INSERT ON {table} BEGIN INSERT INTO item (uid, row_key) SELECT NEW.uid, {name}{more}; END",
        f"CREATE TRIGGER {table}_item_gone AFTER DELETE ON {table} BEGIN DELETE FROM item WHERE uid = OLD.uid; END",
    ]


# The stored rows. Each has its number as primary key and its natural key as UNIQUE; a reference holds the number of the row it means.
# Where a table refers to others it is called `<table>_row`, and `<table>` is a view with the names in place of the numbers: that is
# what everything reads, a SELECT of a caller too. No table may be filled through a view.
CORE_TABLES: tuple[str, ...] = (
    """CREATE TABLE item (
        uid INTEGER PRIMARY KEY,
        row_key TEXT NOT NULL,
        CONSTRAINT item_natural UNIQUE (row_key)
    ) STRICT""",
    """CREATE TABLE row_time (
        uid INTEGER PRIMARY KEY REFERENCES item(uid) ON DELETE CASCADE,
        created_at TEXT,
        updated_at TEXT,
        elsewhere INTEGER NOT NULL CHECK (elsewhere IN (0, 1))
    ) STRICT""",
    """CREATE TABLE source (
        uid INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        kind TEXT NOT NULL REFERENCES vocab_evidence_kind(key),
        location TEXT NOT NULL,
        main_branch TEXT,
        settings_json TEXT NOT NULL CONSTRAINT settings_json CHECK (json_valid(settings_json)),
        CONSTRAINT key_form CHECK (instr(name, '|') = 0 AND instr(name, char(10)) = 0 AND instr(name, char(13)) = 0),
        CONSTRAINT source_natural UNIQUE (name)
    ) STRICT""",
    """CREATE TABLE node (
        uid INTEGER PRIMARY KEY,
        id TEXT NOT NULL,
        type TEXT NOT NULL REFERENCES vocab_node_type(key),
        label TEXT NOT NULL,
        summary TEXT NOT NULL,
        attrs_json TEXT NOT NULL CONSTRAINT attrs_json CHECK (json_valid(attrs_json) AND json_type(attrs_json) = 'object'),
        origin TEXT NOT NULL REFERENCES vocab_origin(key),
        confidence TEXT NOT NULL REFERENCES vocab_confidence(key),
        CONSTRAINT key_form CHECK (instr(id, '|') = 0 AND instr(id, char(10)) = 0 AND instr(id, char(13)) = 0),
        CONSTRAINT tool_checked_by_tool CHECK (confidence <> 'tool-checked' OR origin = 'extract'),
        CONSTRAINT node_natural UNIQUE (id)
    ) STRICT""",
    """CREATE TABLE edge_row (
        uid INTEGER PRIMARY KEY,
        src INTEGER NOT NULL REFERENCES node(uid),
        rel TEXT NOT NULL REFERENCES vocab_rel(key),
        dst INTEGER NOT NULL REFERENCES node(uid),
        origin TEXT NOT NULL REFERENCES vocab_origin(key),
        confidence TEXT NOT NULL REFERENCES vocab_confidence(key),
        CONSTRAINT edge_natural UNIQUE (src, rel, dst),
        CONSTRAINT tool_checked_by_tool CHECK (confidence <> 'tool-checked' OR origin = 'extract'),
        CONSTRAINT to_itself CHECK (src <> dst OR src = 0)
    ) STRICT""",
    """CREATE TABLE evidence_row (
        uid INTEGER PRIMARY KEY,
        item INTEGER NOT NULL REFERENCES item(uid),
        seq INTEGER NOT NULL CONSTRAINT count_from_one CHECK (seq >= 1),
        kind TEXT NOT NULL REFERENCES vocab_evidence_kind(key),
        source INTEGER NOT NULL REFERENCES source(uid),
        locator_json TEXT NOT NULL CONSTRAINT locator_json CHECK (json_valid(locator_json)),
        anchor_json TEXT NOT NULL CONSTRAINT anchor_json CHECK (json_valid(anchor_json)),
        CONSTRAINT evidence_natural UNIQUE (item, seq)
    ) STRICT""",
    """CREATE TABLE chunk_row (
        uid INTEGER PRIMARY KEY,
        chunk_id TEXT NOT NULL,
        source INTEGER NOT NULL REFERENCES source(uid),
        locator_json TEXT NOT NULL CONSTRAINT locator_json CHECK (json_valid(locator_json)),
        anchor_json TEXT NOT NULL CONSTRAINT anchor_json CHECK (json_valid(anchor_json)),
        parent INTEGER REFERENCES chunk_row(uid),
        text TEXT NOT NULL,
        CONSTRAINT key_form CHECK (instr(chunk_id, '|') = 0 AND instr(chunk_id, char(10)) = 0 AND instr(chunk_id, char(13)) = 0),
        CONSTRAINT chunk_natural UNIQUE (chunk_id)
    ) STRICT""",
    """CREATE TABLE chunk_node_row (
        uid INTEGER PRIMARY KEY,
        chunk INTEGER NOT NULL REFERENCES chunk_row(uid),
        node INTEGER NOT NULL REFERENCES node(uid),
        origin TEXT NOT NULL REFERENCES vocab_origin(key),
        confidence TEXT NOT NULL REFERENCES vocab_confidence(key),
        CONSTRAINT tool_checked_by_tool CHECK (confidence <> 'tool-checked' OR origin = 'extract'),
        CONSTRAINT chunk_node_natural UNIQUE (chunk, node)
    ) STRICT""",
    """CREATE TABLE concept (
        uid INTEGER PRIMARY KEY,
        key TEXT NOT NULL,
        phrase TEXT NOT NULL,
        confidence TEXT NOT NULL REFERENCES vocab_confidence(key),
        CONSTRAINT key_form CHECK (instr(key, '|') = 0 AND instr(key, char(10)) = 0 AND instr(key, char(13)) = 0),
        CONSTRAINT key_empty CHECK (trim(key, char(""" + _BLANK + """)) <> ''),
        CONSTRAINT tool_checked_by_tool CHECK (confidence <> 'tool-checked'),
        CONSTRAINT concept_natural UNIQUE (key)
    ) STRICT""",
    """CREATE TABLE concept_rel_row (
        uid INTEGER PRIMARY KEY,
        src INTEGER NOT NULL REFERENCES concept(uid),
        rel TEXT NOT NULL REFERENCES vocab_concept_rel(key),
        dst INTEGER NOT NULL REFERENCES concept(uid),
        evidence TEXT NOT NULL,
        confidence TEXT NOT NULL REFERENCES vocab_confidence(key),
        CONSTRAINT tool_checked_by_tool CHECK (confidence <> 'tool-checked'),
        CONSTRAINT concept_rel_natural UNIQUE (src, rel, dst)
    ) STRICT""",
    """CREATE TABLE term_row (
        uid INTEGER PRIMARY KEY,
        term TEXT NOT NULL CONSTRAINT word_small CHECK (term = lower(term)),
        concept INTEGER NOT NULL REFERENCES concept(uid),
        origin TEXT NOT NULL REFERENCES vocab_origin(key),
        evidence TEXT NOT NULL,
        confidence TEXT NOT NULL REFERENCES vocab_confidence(key),
        CONSTRAINT key_form CHECK (instr(term, '|') = 0 AND instr(term, char(10)) = 0 AND instr(term, char(13)) = 0),
        CONSTRAINT tool_checked_by_tool CHECK (confidence <> 'tool-checked' OR origin = 'extract'),
        CONSTRAINT term_natural UNIQUE (term, concept)
    ) STRICT""",
    """CREATE TABLE node_concept_row (
        uid INTEGER PRIMARY KEY,
        node INTEGER NOT NULL REFERENCES node(uid),
        concept INTEGER NOT NULL REFERENCES concept(uid),
        evidence TEXT NOT NULL,
        confidence TEXT NOT NULL REFERENCES vocab_confidence(key),
        CONSTRAINT tool_checked_by_tool CHECK (confidence <> 'tool-checked'),
        CONSTRAINT node_concept_natural UNIQUE (node, concept)
    ) STRICT""",
    """CREATE TABLE former_name_row (
        uid INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        node INTEGER NOT NULL REFERENCES node(uid),
        CONSTRAINT former_name_natural UNIQUE (name, node)
    ) STRICT""",
    "CREATE INDEX former_name_by_node ON former_name_row (node)",
    """CREATE TABLE review_row (
        uid INTEGER PRIMARY KEY,
        item INTEGER NOT NULL REFERENCES item(uid),
        round INTEGER NOT NULL CONSTRAINT count_from_one CHECK (round >= 1),
        verdict TEXT NOT NULL REFERENCES vocab_verdict(key),
        row_sha256 TEXT NOT NULL CONSTRAINT review_hash CHECK (length(row_sha256) = 64 AND row_sha256 NOT GLOB '*[^0-9a-f]*' AND instr(row_sha256, char(0)) = 0),
        reason TEXT NOT NULL,
        reviewer_checklist_version TEXT NOT NULL,
        reviewed_at TEXT NOT NULL,
        CONSTRAINT review_natural UNIQUE (item, round)
    ) STRICT""",
    """CREATE TABLE schema_migration (
        uid INTEGER PRIMARY KEY,
        version TEXT NOT NULL,
        pack TEXT NOT NULL,
        applied_at TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        CONSTRAINT key_form CHECK (instr(version, '|') = 0 AND instr(version, char(10)) = 0 AND instr(version, char(13)) = 0),
        CONSTRAINT schema_migration_natural UNIQUE (version)
    ) STRICT""",
    # A foreign key needs an index at its own end too: without one, deleting a row reads the whole table that refers to it.
    # The UNIQUE keys above serve the first column of each; these serve the others.
    "CREATE INDEX edge_by_dst ON edge_row (dst, rel)",
    "CREATE INDEX evidence_by_source ON evidence_row (source)",
    "CREATE INDEX chunk_by_doc ON chunk_row (source, json_extract(locator_json, '$.doc_id'))",
    "CREATE INDEX chunk_by_parent ON chunk_row (parent) WHERE parent IS NOT NULL",
    "CREATE INDEX chunk_node_by_node ON chunk_node_row (node, chunk)",
    "CREATE INDEX concept_rel_by_dst ON concept_rel_row (dst)",
    "CREATE INDEX term_by_concept ON term_row (concept)",
    "CREATE INDEX node_concept_by_concept ON node_concept_row (concept)",
    *_named("source", "'source:' || NEW.name"),
    *_named("node", "'node:' || NEW.id"),
    *_named("concept", "'concept:' || NEW.key"),
    *_named("edge_row", "'edge:' || s.id || '|' || NEW.rel || '|' || d.id", " FROM node s, node d WHERE s.uid = NEW.src AND d.uid = NEW.dst"),
    *_named("chunk_node_row", "'chunk_node:' || c.chunk_id || '|' || n.id", " FROM chunk_row c, node n WHERE c.uid = NEW.chunk AND n.uid = NEW.node"),
    *_named("concept_rel_row", "'concept_rel:' || s.key || '|' || NEW.rel || '|' || d.key", " FROM concept s, concept d WHERE s.uid = NEW.src AND d.uid = NEW.dst"),
    *_named("term_row", "'term:' || NEW.term || '|' || c.key", " FROM concept c WHERE c.uid = NEW.concept"),
    *_named("node_concept_row", "'node_concept:' || n.id || '|' || c.key", " FROM node n, concept c WHERE n.uid = NEW.node AND c.uid = NEW.concept"),
    *(f"CREATE TRIGGER {table}_number_stays BEFORE UPDATE OF uid ON {table} WHEN NEW.uid <> OLD.uid BEGIN SELECT RAISE(ABORT, 'number_stays'); END"
      for table in ("source", "node", "edge_row", "evidence_row", "chunk_row", "chunk_node_row", "concept", "concept_rel_row", "term_row",
                    "node_concept_row", "review_row", "schema_migration")),
    *(f"CREATE TRIGGER {table}_not_reviewable BEFORE INSERT ON {table} WHEN EXISTS (SELECT 1 FROM source WHERE uid = NEW.item)"
      " BEGIN SELECT RAISE(ABORT, 'not_reviewable'); END" for table in ("evidence_row", "review_row")),
    """CREATE VIEW edge AS SELECT e.uid, s.id AS src, e.rel, d.id AS dst, e.origin, e.confidence
    FROM edge_row e JOIN node s ON s.uid = e.src JOIN node d ON d.uid = e.dst""",
    """CREATE VIEW evidence AS SELECT e.uid, i.row_key, e.seq, e.kind, s.name AS source, e.locator_json, e.anchor_json
    FROM evidence_row e JOIN item i ON i.uid = e.item JOIN source s ON s.uid = e.source""",
    """CREATE VIEW chunk AS SELECT c.uid, c.chunk_id, s.name AS source, c.locator_json, c.anchor_json, p.chunk_id AS parent_id, c.text
    FROM chunk_row c JOIN source s ON s.uid = c.source LEFT JOIN chunk_row p ON p.uid = c.parent""",
    """CREATE VIEW chunk_node AS SELECT l.uid, c.chunk_id, n.id AS node_id, l.origin, l.confidence
    FROM chunk_node_row l JOIN chunk_row c ON c.uid = l.chunk JOIN node n ON n.uid = l.node""",
    """CREATE VIEW concept_rel AS SELECT r.uid, s.key AS src, r.rel, d.key AS dst, r.evidence, r.confidence
    FROM concept_rel_row r JOIN concept s ON s.uid = r.src JOIN concept d ON d.uid = r.dst""",
    """CREATE VIEW term AS SELECT t.uid, t.term, c.key AS concept, t.origin, t.evidence, t.confidence
    FROM term_row t JOIN concept c ON c.uid = t.concept""",
    """CREATE VIEW node_concept AS SELECT l.uid, n.id AS node_id, c.key AS concept, l.evidence, l.confidence
    FROM node_concept_row l JOIN node n ON n.uid = l.node JOIN concept c ON c.uid = l.concept""",
    "CREATE VIEW former_name AS SELECT f.uid, f.name, n.id AS node FROM former_name_row f JOIN node n ON n.uid = f.node",
    """CREATE VIEW review AS SELECT r.uid, i.row_key, r.round, r.verdict, r.row_sha256, r.reason, r.reviewer_checklist_version, r.reviewed_at
    FROM review_row r JOIN item i ON i.uid = r.item""",
)


def _sql_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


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
    pairs = supported_types(pack)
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
    pairs = joined_types(pack)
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


_VOCABULARY_TABLES = (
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
    *(
        f"""CREATE TABLE vocab_{name} (
            key TEXT PRIMARY KEY
        ) WITHOUT ROWID, STRICT"""
        for name in ("confidence", "origin", "verdict")
    ),
)
# The tables a build fills, their indexes, and what keeps a review.
_BUILT_TABLES = (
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
    *(
        f"""CREATE TRIGGER trg_review_no_{what.lower()}
        BEFORE {what} ON review_row WHEN NOT EXISTS (SELECT 1 FROM syncing)
        BEGIN
          SELECT RAISE(ABORT, 'review_stays');
        END"""
        for what in ("UPDATE", "DELETE")
    ),
)


def generate_sqlite_ddl(pack: Pack) -> list[str]:
    """Generate STRICT, WITHOUT ROWID SQLite DDL + triggers from `pack`."""
    return [
        *_VOCABULARY_TABLES,
        *CORE_TABLES,
        *_BUILT_TABLES,
        _edge_endpoint_triggers("INSERT"),
        _edge_endpoint_triggers("UPDATE"),
        *_node_attrs_triggers(pack, "INSERT"),
        *_node_attrs_triggers(pack, "UPDATE"),
        *_pair_ddl(pack),
        *_evidence_ddl(pack),
    ]
