"""The tables of the stored rows in SQLite, what refers to what, and the number that each row is stored under."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from kagkit.domain import tsid
from kagkit.domain.model import TABLE_ORDER, Rows, row_pk_tuple
from kagkit.domain.row_hash import KEY_SEP, parse_row_key, row_key_for_row
from kagkit.domain.row_time import TIMED_TABLES
from kagkit.domain.row_uids import Key, Uids, first_key, key_of

# Column that names another row -> (what it names, how the column with its number is called).
REFERENCES: dict[str, dict[str, tuple[str, str]]] = {
    "edge": {"src": ("node", "src"), "dst": ("node", "dst")},
    "evidence": {"row_key": ("item", "item"), "source": ("source", "source")},
    "chunk": {"source": ("source", "source"), "parent_id": ("chunk", "parent")},
    "chunk_node": {"chunk_id": ("chunk", "chunk"), "node_id": ("node", "node")},
    "concept_rel": {"src": ("concept", "src"), "dst": ("concept", "dst")},
    "term": {"concept": ("concept", "concept")},
    "node_concept": {"node_id": ("node", "node"), "concept": ("concept", "concept")},
    "review": {"row_key": ("item", "item")},
    "former_name": {"node": ("node", "node")},
}
NAMED = {"source": "name", "node": "id", "chunk": "chunk_id", "concept": "key"}  # what others refer to by this column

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


def with_parents(rows: Rows, keys: Iterable[tuple[str, tuple[Any, ...]]]) -> Rows:
    """The rows with these keys (table, primary key), their evidence and reviews, and every row that one of them refers to, up to
    those that refer to nothing. A row that is not there is simply missing."""
    todo = list(keys)
    named = {f"{table}:{KEY_SEP.join(map(str, pk))}" for table, pk in todo}
    todo += [(table, row_pk_tuple(table, row)) for table in ("evidence", "review") for row in rows.table(table) if row["row_key"] in named]
    there: dict[str, dict[tuple[Any, ...], dict[str, Any]]] = {}
    found: dict[str, dict[tuple[Any, ...], dict[str, Any]]] = {}
    while todo:
        table, pk = todo.pop()
        if table not in there:
            there[table], found[table] = rows.by_key(table), {}
        row = there[table].get(pk)
        if row is None or pk in found[table]:
            continue
        found[table][pk] = row
        for column, (kind, _) in REFERENCES.get(table, {}).items():
            if kind != "item":
                todo.append((kind, (row[column],)))
            elif row[column].partition(":")[0] in TIMED_TABLES:
                try:
                    todo.append(parse_row_key(row[column]))
                except ValueError:  # no key of any row
                    pass
    made = Rows()
    for table, items in found.items():
        made.set_table(table, list(items.values()))
    return made


def numbers_for(rows: Rows, uids: Uids) -> dict[Key, int]:
    """The number of every row: the one it is stored with, else the first free one that its key makes. A view holds rows that are
    stored nowhere, such as passages cut again and rows of a test."""
    found, taken = {}, set(uids.values())
    for table in TABLE_ORDER:
        for row in rows.table(table):
            key, turn = key_of(table, row), 0
            if (uid := uids.get(key)) is None:
                while (uid := tsid.from_key(table, first_key(table, row), turn)) in taken:
                    turn += 1
                taken.add(uid)
            found[key] = uid
    return found


def numbers_by_name(rows: Rows, numbers: Mapping[Key, int]) -> dict[str, dict[Any, int]]:
    """Kind of row -> the name it is referred to by -> its number. Of all rows at once: evidence stands before the rows that
    it supports, so no table may be filled with what only the tables before it have told."""
    found: dict[str, dict[Any, int]] = {kind: {} for kind in (*NAMED, "item")}
    for table in TABLE_ORDER:
        if table not in NAMED and table not in TIMED_TABLES:
            continue
        for row in rows.table(table):
            uid = numbers[key_of(table, row)]
            if table in NAMED:
                found[table][row[NAMED[table]]] = uid
            if table in TIMED_TABLES:
                found["item"][row_key_for_row(table, row)] = uid
    return found
