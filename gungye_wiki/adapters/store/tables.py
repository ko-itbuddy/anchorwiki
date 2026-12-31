"""The rules and the views of the store in SQLite that Peewee has no words for: triggers and views. The tables themselves are models
(`models.py` for the stored rows, `built_tables.py` for what a build makes of them, `subtypes.py` for 1:1 extensions and child tables).

A `SELECT RAISE(…)` here is no read: it is the body of a trigger, DDL that SQLite keeps as text and runs with NEW and OLD."""

from __future__ import annotations

from gungye_wiki.adapters.store.subtypes import subtype_rules_and_views
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.validator import joined_types, supported_types


def _named(table: str, name: str, more: str = "") -> list[str]:
    """The triggers that keep `item` in step with a table: every row that can be reviewed or has times stands in `item` under its number."""
    return [
        f"CREATE TRIGGER {table}_item AFTER INSERT ON {table} BEGIN INSERT INTO item (uid, row_key) SELECT NEW.uid, {name}{more}; END",
        f"CREATE TRIGGER {table}_item_gone AFTER DELETE ON {table} BEGIN DELETE FROM item WHERE uid = OLD.uid; END",
    ]


# Each stored row has its number as primary key and its natural key as UNIQUE; a reference holds the number of the row it means.
# Where a table refers to others it is called `<table>_row`, and `<table>` is a view with the names in place of the numbers: that is
# what everything reads, a SELECT of a caller too. No table may be filled through a view.
CORE_RULES: tuple[str, ...] = (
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
    """CREATE VIEW evidence AS SELECT e.uid, i.row_key, e.seq, e.kind, s.name AS source
    FROM evidence_row e JOIN item i ON i.uid = e.item JOIN source s ON s.uid = e.source""",
    """CREATE VIEW chunk AS SELECT c.uid, c.chunk_id, s.name AS source, p.chunk_id AS parent_id, c.text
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


def _edge_endpoint_triggers(timing: str) -> str:
    """Checks edge endpoint types against normalized `vocab_rel_end` (zero JSON)."""
    def ends(column: str, side: str, rule: str) -> str:
        return (
            f"  SELECT RAISE(ABORT, '{rule}') FROM node n\n"
            f"  WHERE n.uid = NEW.{column}\n"
            f"    AND EXISTS (SELECT 1 FROM vocab_rel WHERE key = NEW.rel)\n"
            f"    AND NOT EXISTS (SELECT 1 FROM vocab_rel_end e WHERE e.rel = NEW.rel AND e.side = '{side}' AND e.node_type = n.type);\n"
        )
    return (
        f"CREATE TRIGGER trg_edge_endpoints_{timing.lower()}\nBEFORE {timing} ON edge_row\nBEGIN\n"
        + ends("src", "src", "start_type") + ends("dst", "dst", "end_type") + "END"
    )


def _evidence_triggers(pack: Pack) -> list[str]:
    if not supported_types(pack):
        return []
    return [
        *(f"CREATE TRIGGER trg_evidence_type_{timing.lower()} BEFORE {timing} ON evidence_row\n"
        "WHEN EXISTS (SELECT 1 FROM vocab_evidence_type WHERE kind = NEW.kind)\nBEGIN\n"
        "  SELECT RAISE(ABORT, 'evidence_kind') FROM node n WHERE n.uid = NEW.item\n"
        "    AND NOT EXISTS (SELECT 1 FROM vocab_evidence_type WHERE kind = NEW.kind AND node_type = n.type);\nEND"
          for timing in ("INSERT", "UPDATE")),
    ]


def _pair_triggers(pack: Pack) -> list[str]:
    if not joined_types(pack):
        return []
    return [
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


# A review stays, except inside the transaction that brings the database up to the files.
_REVIEW_STAYS = tuple(
    f"""CREATE TRIGGER trg_review_no_{what.lower()}
    BEFORE {what} ON review_row WHEN NOT EXISTS (SELECT 1 FROM syncing)
    BEGIN
      SELECT RAISE(ABORT, 'review_stays');
    END"""
    for what in ("UPDATE", "DELETE")
)


def rules_and_views(pack: Pack) -> list[str]:
    """The statements that go into a database when its tables are made."""
    return [
        *CORE_RULES,
        *_REVIEW_STAYS,
        _edge_endpoint_triggers("INSERT"),
        _edge_endpoint_triggers("UPDATE"),
        *_pair_triggers(pack),
        *_evidence_triggers(pack),
        *subtype_rules_and_views(pack),
    ]
