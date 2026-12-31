"""What the wide search and the SELECTs of callers use of the store, held still while the store changes beneath.

A SELECT of a caller names tables and columns of the database, so each of them is written down here.
"""

from __future__ import annotations

import inspect
import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from scripts import build as build_cli  # noqa: E402
from tests.test_groups_store import GroupCase  # noqa: E402

# Name -> columns in their order, each with its type as SQLite tells it. FTS5 gives the columns of its own tables none.
VIEWS = {
    "chunk": "uid INTEGER, chunk_id TEXT, source TEXT, parent_id TEXT, text TEXT",
    "chunk_node": "uid INTEGER, chunk_id TEXT, node_id TEXT, origin TEXT, confidence TEXT",
    "concept_rel": "uid INTEGER, src TEXT, rel TEXT, dst TEXT, evidence TEXT, confidence TEXT",
    "edge": "uid INTEGER, src TEXT, rel TEXT, dst TEXT, origin TEXT, confidence TEXT",
    "edge_sets_value": "src TEXT, dst TEXT, edge_uid INTEGER, from TEXT, if_empty TEXT",
    "edge_uses_value": "src TEXT, dst TEXT, edge_uid INTEGER, if_empty TEXT",
    "evidence": "uid INTEGER, row_key TEXT, seq INTEGER, kind TEXT, source TEXT",
    "former_name": "uid INTEGER, name TEXT, node TEXT",
    "node_binding": "node_id TEXT, node_uid INTEGER, base TEXT, client TEXT, prefix TEXT, schema TEXT, server TEXT",
    "node_class": "node_id TEXT, node_uid INTEGER, language TEXT, path TEXT, symbol TEXT",
    "node_cluster": "node_id TEXT, node_uid INTEGER, grouper TEXT, key TEXT",
    "node_column": "node_id TEXT, node_uid INTEGER, auto_increment INTEGER, charset TEXT, collation TEXT, comment TEXT, environment TEXT, generated INTEGER, has_default INTEGER, key TEXT, nullable INTEGER, type TEXT",
    "node_concept": "uid INTEGER, node_id TEXT, concept TEXT, evidence TEXT, confidence TEXT",
    "node_database": "node_id TEXT, node_uid INTEGER, environment TEXT",
    "node_decision": "node_id TEXT, node_uid INTEGER, changed TEXT, decided_by TEXT, decided_on TEXT, default TEXT, owner TEXT, question TEXT, state TEXT",
    "node_deployment": "node_id TEXT, node_uid INTEGER, branch TEXT, environment TEXT, service TEXT",
    "node_environment": "node_id TEXT, node_uid INTEGER, branch TEXT, description TEXT, host_name TEXT",
    "node_external_system": "node_id TEXT, node_uid INTEGER, endpoint_env TEXT, kind TEXT",
    "node_field": "node_id TEXT, node_uid INTEGER, name TEXT, nullable INTEGER, path TEXT, side TEXT, symbol TEXT, type TEXT",
    "node_function": "node_id TEXT, node_uid INTEGER, language TEXT, path TEXT, symbol TEXT",
    "node_gap": "node_id TEXT, node_uid INTEGER, base TEXT, filled_by TEXT, from TEXT, kind TEXT, method TEXT, path TEXT, raw TEXT, reason TEXT, rel TEXT, state TEXT, tool TEXT, waits INTEGER",
    "node_grouping": "node_id TEXT, node_uid INTEGER, grouper TEXT, groups INTEGER, input TEXT, members INTEGER, result TEXT, version TEXT",
    "node_idea": "node_id TEXT, node_uid INTEGER, proposed_on TEXT, reason TEXT, status TEXT",
    "node_incident": "node_id TEXT, node_uid INTEGER, occurred_on TEXT, runbook TEXT, severity TEXT, status TEXT",
    "node_infra_resource": "node_id TEXT, node_uid INTEGER, endpoint_env TEXT, environment TEXT, kind TEXT",
    "node_job": "node_id TEXT, node_uid INTEGER, path TEXT, summary_ko TEXT, symbols TEXT, terms_en TEXT",
    "node_measurement": "node_id TEXT, node_uid INTEGER, environment TEXT, measured_on TEXT, method TEXT, precision TEXT, unit TEXT, value BLOB",
    "node_module": "node_id TEXT, node_uid INTEGER, buttons TEXT, language TEXT, path TEXT, titles TEXT",
    "node_option": "node_id TEXT, node_uid INTEGER, rejected_because TEXT",
    "node_policy_rule": "node_id TEXT, node_uid INTEGER, doc_id TEXT, section TEXT",
    "node_procedure": "node_id TEXT, node_uid INTEGER, body TEXT, database TEXT, schema TEXT",
    "node_queue": "node_id TEXT, node_uid INTEGER, broker TEXT, kind TEXT",
    "node_route": "node_id TEXT, node_uid INTEGER, method TEXT, path TEXT",
    "node_schedule": "node_id TEXT, node_uid INTEGER, setting TEXT, when TEXT",
    "node_schema": "node_id TEXT, node_uid INTEGER, database TEXT, environment TEXT",
    "node_source_index": "node_id TEXT, node_uid INTEGER, commit TEXT, source TEXT, tree TEXT",
    "node_t_a0e07c467307": "node_id TEXT, node_uid INTEGER, item TEXT, item_type TEXT, kb TEXT, kb_id TEXT, url TEXT",
    "node_table": "node_id TEXT, node_uid INTEGER, charset TEXT, collation TEXT, comment TEXT, database TEXT, engine TEXT, environment TEXT, incomplete INTEGER, schema TEXT",
    "node_topic": "node_id TEXT, node_uid INTEGER, synonyms TEXT",
    "node_trigger": "node_id TEXT, node_uid INTEGER, database TEXT, schema TEXT, table TEXT, timing TEXT",
    "review": "uid INTEGER, row_key TEXT, round INTEGER, verdict TEXT, row_sha256 TEXT, reason TEXT, reviewer_checklist_version TEXT, reviewed_at TEXT",
    "term": "uid INTEGER, term TEXT, concept TEXT, origin TEXT, evidence TEXT, confidence TEXT",
}
TABLES = {
    "build_info": "key TEXT, value TEXT",
    "chunk_anchor": "chunk_uid INTEGER, sha256 TEXT, commit TEXT, revision TEXT, version TEXT, effective_from TEXT, retrieved_at TEXT, file TEXT, snapshot TEXT, snippet TEXT, items_read TEXT",
    "chunk_anchor_extra": "chunk_uid INTEGER, field TEXT, val_type TEXT, val_text TEXT, val_int INTEGER, val_real REAL",
    "chunk_fts": "title, body, chunk_fts, rank",
    "chunk_fts_config": "k, v",
    "chunk_fts_data": "id INTEGER, block BLOB",
    "chunk_fts_docsize": "id INTEGER, sz BLOB",
    "chunk_fts_idx": "segid, term, pgno",
    "chunk_fts_key": "docid INTEGER, chunk_id TEXT, document INTEGER",
    "chunk_locator": "chunk_uid INTEGER, path TEXT, line INTEGER, line_end INTEGER, symbol TEXT, doc_id TEXT, section TEXT, paragraph INTEGER, file TEXT, unit_id TEXT, unit_kind TEXT, connector TEXT, origin_url TEXT, page_id TEXT, file_key TEXT, node_id TEXT, ticket_key TEXT, ticket_status TEXT, act TEXT, article TEXT, clause INTEGER, item TEXT, said TEXT, not_named_at TEXT, from TEXT",
    "chunk_locator_extra": "chunk_uid INTEGER, field TEXT, val_type TEXT, val_text TEXT, val_int INTEGER, val_real REAL",
    "chunk_node_row": "uid INTEGER, chunk INTEGER, node INTEGER, origin TEXT, confidence TEXT",
    "chunk_node_rule": "chunk_id TEXT, node_id TEXT, matched_literal TEXT",
    "chunk_row": "uid INTEGER, chunk_id TEXT, source INTEGER, parent INTEGER, text TEXT",
    "concept": "uid INTEGER, key TEXT, phrase TEXT, confidence TEXT",
    "concept_name": "name TEXT, concept TEXT",
    "concept_rel_row": "uid INTEGER, src INTEGER, rel TEXT, dst INTEGER, evidence TEXT, confidence TEXT",
    "document": "no INTEGER, path TEXT",
    "document_letters": "letters TEXT, document INTEGER",
    "edge_row": "uid INTEGER, src INTEGER, rel TEXT, dst INTEGER, origin TEXT, confidence TEXT",
    "edge_sets_value_row": "edge_uid INTEGER, from TEXT, if_empty TEXT",
    "edge_uses_value_row": "edge_uid INTEGER, if_empty TEXT",
    "evidence_anchor": "evidence_uid INTEGER, sha256 TEXT, commit TEXT, revision TEXT, version TEXT, effective_from TEXT, retrieved_at TEXT, file TEXT, snapshot TEXT, snippet TEXT, items_read TEXT",
    "evidence_anchor_extra": "evidence_uid INTEGER, field TEXT, val_type TEXT, val_text TEXT, val_int INTEGER, val_real REAL",
    "evidence_locator": "evidence_uid INTEGER, path TEXT, line INTEGER, line_end INTEGER, symbol TEXT, doc_id TEXT, section TEXT, paragraph INTEGER, file TEXT, unit_id TEXT, unit_kind TEXT, connector TEXT, origin_url TEXT, page_id TEXT, file_key TEXT, node_id TEXT, ticket_key TEXT, ticket_status TEXT, act TEXT, article TEXT, clause INTEGER, item TEXT, said TEXT, not_named_at TEXT, from TEXT",
    "evidence_locator_extra": "evidence_uid INTEGER, field TEXT, val_type TEXT, val_text TEXT, val_int INTEGER, val_real REAL",
    "evidence_row": "uid INTEGER, item INTEGER, seq INTEGER, kind TEXT, source INTEGER",
    "former_name_row": "uid INTEGER, name TEXT, node INTEGER",
    "group_member": "grp TEXT, no INTEGER",
    "group_row": "no INTEGER, id TEXT, words INTEGER",
    "group_size": "grp TEXT, members INTEGER",
    "group_word": "word TEXT, no INTEGER",
    "item": "uid INTEGER, row_key TEXT",
    "known_word": "no INTEGER, word TEXT, pairs INTEGER",
    "node": "uid INTEGER, id TEXT, type TEXT, label TEXT, summary TEXT, origin TEXT, confidence TEXT",
    "node_attr": "field TEXT, node_id TEXT, val ANY",
    "node_binding_row": "node_uid INTEGER, base TEXT, client TEXT, prefix TEXT, schema TEXT, server TEXT",
    "node_class_row": "node_uid INTEGER, language TEXT, path TEXT, symbol TEXT",
    "node_cluster_row": "node_uid INTEGER, grouper TEXT, key TEXT",
    "node_column_row": "node_uid INTEGER, auto_increment INTEGER, charset TEXT, collation TEXT, comment TEXT, environment TEXT, generated INTEGER, has_default INTEGER, key TEXT, nullable INTEGER, type TEXT",
    "node_concept_row": "uid INTEGER, node INTEGER, concept INTEGER, evidence TEXT, confidence TEXT",
    "node_database_row": "node_uid INTEGER, environment TEXT",
    "node_decision_row": "node_uid INTEGER, changed TEXT, decided_by TEXT, decided_on TEXT, default TEXT, owner TEXT, question TEXT, state TEXT",
    "node_deployment_row": "node_uid INTEGER, branch TEXT, environment TEXT, service TEXT",
    "node_environment_row": "node_uid INTEGER, branch TEXT, description TEXT, host_name TEXT",
    "node_external_system_row": "node_uid INTEGER, endpoint_env TEXT, kind TEXT",
    "node_field_row": "node_uid INTEGER, name TEXT, nullable INTEGER, path TEXT, side TEXT, symbol TEXT, type TEXT",
    "node_fts": "id_tokens, label, summary, words, node_fts, rank",
    "node_fts_config": "k, v",
    "node_fts_data": "id INTEGER, block BLOB",
    "node_fts_docsize": "id INTEGER, sz BLOB",
    "node_fts_idx": "segid, term, pgno",
    "node_fts_key": "docid INTEGER, id TEXT",
    "node_function_param": "node_uid INTEGER, n INTEGER, seq INTEGER, name TEXT, type TEXT, optional INTEGER, keywords INTEGER, variadic INTEGER",
    "node_function_row": "node_uid INTEGER, language TEXT, path TEXT, symbol TEXT",
    "node_function_signature": "node_uid INTEGER, n INTEGER, returns TEXT",
    "node_gap_candidate": "node_uid INTEGER, seq INTEGER, candidate TEXT",
    "node_gap_row": "node_uid INTEGER, base TEXT, filled_by TEXT, from TEXT, kind TEXT, method TEXT, path TEXT, raw TEXT, reason TEXT, rel TEXT, state TEXT, tool TEXT, waits INTEGER",
    "node_grouping_row": "node_uid INTEGER, grouper TEXT, groups INTEGER, input TEXT, members INTEGER, result TEXT, version TEXT",
    "node_idea_row": "node_uid INTEGER, proposed_on TEXT, reason TEXT, status TEXT",
    "node_incident_row": "node_uid INTEGER, occurred_on TEXT, runbook TEXT, severity TEXT, status TEXT",
    "node_infra_resource_row": "node_uid INTEGER, endpoint_env TEXT, environment TEXT, kind TEXT",
    "node_job_row": "node_uid INTEGER, path TEXT, summary_ko TEXT, symbols TEXT, terms_en TEXT",
    "node_measurement_row": "node_uid INTEGER, environment TEXT, measured_on TEXT, method TEXT, precision TEXT, unit TEXT, value ANY",
    "node_module_row": "node_uid INTEGER, buttons TEXT, language TEXT, path TEXT, titles TEXT",
    "node_name": "name TEXT, node_id TEXT",
    "node_option_row": "node_uid INTEGER, rejected_because TEXT",
    "node_policy_rule_row": "node_uid INTEGER, doc_id TEXT, section TEXT",
    "node_procedure_row": "node_uid INTEGER, body TEXT, database TEXT, schema TEXT",
    "node_queue_row": "node_uid INTEGER, broker TEXT, kind TEXT",
    "node_review": "node_id TEXT, verdict TEXT",
    "node_route_row": "node_uid INTEGER, method TEXT, path TEXT",
    "node_schedule_row": "node_uid INTEGER, setting TEXT, when TEXT",
    "node_schema_row": "node_uid INTEGER, database TEXT, environment TEXT",
    "node_source": "source TEXT, node_id TEXT",
    "node_source_index_entry": "node_uid INTEGER, list TEXT, seq INTEGER, name TEXT, value TEXT",
    "node_source_index_row": "node_uid INTEGER, commit TEXT, source TEXT, tree TEXT",
    "node_t_a0e07c467307_row": "node_uid INTEGER, item TEXT, item_type TEXT, kb TEXT, kb_id TEXT, url TEXT",
    "node_table_key": "node_uid INTEGER, seq INTEGER, kind TEXT, name TEXT",
    "node_table_key_column": "node_uid INTEGER, key_seq INTEGER, seq INTEGER, column TEXT",
    "node_table_row": "node_uid INTEGER, charset TEXT, collation TEXT, comment TEXT, database TEXT, engine TEXT, environment TEXT, incomplete INTEGER, schema TEXT",
    "node_topic_row": "node_uid INTEGER, synonyms TEXT",
    "node_trigger_row": "node_uid INTEGER, database TEXT, schema TEXT, table TEXT, timing TEXT",
    "null_edge_attr": "edge_uid INTEGER, field TEXT",
    "null_node_attr": "node_uid INTEGER, field TEXT",
    "review_row": "uid INTEGER, item INTEGER, round INTEGER, verdict TEXT, row_sha256 TEXT, reason TEXT, reviewer_checklist_version TEXT, reviewed_at TEXT",
    "row_time": "uid INTEGER, created_at TEXT, updated_at TEXT, elsewhere INTEGER",
    "said_fts": "words, said_fts, rank",
    "said_fts_config": "k, v",
    "said_fts_data": "id INTEGER, block BLOB",
    "said_fts_docsize": "id INTEGER, sz BLOB",
    "said_fts_idx": "segid, term, pgno",
    "schema_migration": "uid INTEGER, version TEXT, pack TEXT, applied_at TEXT, sha256 TEXT",
    "source": "uid INTEGER, name TEXT, kind TEXT, location TEXT, main_branch TEXT",
    "source_setting": "source_uid INTEGER, entry_id INTEGER, parent_id INTEGER, key_name TEXT, seq INTEGER, val_type TEXT, val_text TEXT, val_int INTEGER, val_real REAL",
    "syncing": "n INTEGER",
    "term_row": "uid INTEGER, term TEXT, concept INTEGER, origin TEXT, evidence TEXT, confidence TEXT",
    "term_rule": "term TEXT, node_id TEXT, rule_kind TEXT",
    "vocab_concept_rel": "key TEXT",
    "vocab_confidence": "key TEXT",
    "vocab_evidence_field": "kind TEXT, name TEXT, field_type TEXT, required INTEGER",
    "vocab_evidence_kind": "key TEXT, adapter TEXT",
    "vocab_evidence_type": "kind TEXT, node_type TEXT",
    "vocab_node_field": "node_type TEXT, name TEXT, col_name TEXT, field_type TEXT, required INTEGER",
    "vocab_node_type": "key TEXT, label_ko TEXT, original TEXT, subtype_table TEXT",
    "vocab_origin": "key TEXT",
    "vocab_rel": "key TEXT, label_ko TEXT, subtype_table TEXT",
    "vocab_rel_end": "rel TEXT, side TEXT, node_type TEXT",
    "vocab_rel_field": "rel TEXT, name TEXT, col_name TEXT, field_type TEXT, required INTEGER",
    "vocab_rel_pair": "rel TEXT, src TEXT, dst TEXT",
    "vocab_verdict": "key TEXT",
    "word_pair": "pair TEXT, no INTEGER",
}


def _column_spec(table: str, column: tuple[object, ...]) -> str:
    name, kind = str(column[1]), str(column[2])
    # Newer SQLite reports BLOB for FTS5's hidden self-named column where earlier builds reported "".
    if table.endswith("_fts") and name == table and kind == "BLOB":
        kind = ""
    return f"{name} {kind}".rstrip()


class TestWhatSearchUses(GroupCase):
    def setUp(self) -> None:
        super().setUp()
        code, said = self.cli(build_cli)
        self.assertEqual(code, 0, said)
        self.db = self.kb / "kb.db"

    def test_the_class_and_its_two_reads_keep_their_form(self) -> None:
        self.assertEqual((SqliteStore.__module__, SqliteStore.__qualname__), ("gungye_wiki.adapters.store.sqlite_store", "SqliteStore"))
        self.assertEqual(str(inspect.signature(SqliteStore)), "(db_path: 'str') -> 'None'")
        self.assertEqual(str(inspect.signature(SqliteStore.load_all)), "(self, without: 'tuple[str, ...]' = ()) -> 'Rows'")
        self.assertEqual(str(inspect.signature(SqliteStore.select_ids)), "(self, sql: 'str', limit: 'int', seconds: 'float' = 10.0) -> 'list[str]'")

    def test_column_spec_normalizes_only_hidden_fts_self_column(self) -> None:
        self.assertEqual(_column_spec("chunk_fts", (2, "chunk_fts", "BLOB", 0, None, 0)), "chunk_fts")
        self.assertEqual(_column_spec("node_fts", (4, "node_fts", "", 0, None, 0)), "node_fts")
        self.assertEqual(_column_spec("chunk_fts", (0, "title", "BLOB", 0, None, 0)), "title BLOB")
        self.assertEqual(_column_spec("chunk_fts_data", (1, "block", "BLOB", 0, None, 0)), "block BLOB")
        self.assertEqual(_column_spec("node", (0, "node", "BLOB", 0, None, 0)), "node BLOB")

    def test_every_table_and_view_keeps_its_name_and_columns(self) -> None:
        found: dict[str, dict[str, str]] = {"table": {}, "view": {}}
        with closing(sqlite3.connect(self.db)) as conn:
            for kind, name in conn.execute("SELECT type, name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall():
                columns = conn.execute(f'PRAGMA table_xinfo("{name}")')
                found[kind][name] = ", ".join(_column_spec(name, column) for column in columns)
        self.assertEqual(found["view"], VIEWS)
        self.assertEqual(found["table"], TABLES)

    def test_a_select_of_a_caller_cannot_write_or_say_more(self) -> None:
        store = SqliteStore(str(self.db))
        before = self.db.read_bytes()
        self.assertEqual(len(store.select_ids("SELECT id FROM node", 10)), 4)
        for sql in ("DELETE FROM node", "UPDATE node SET label = 'x'", "INSERT INTO syncing VALUES (1)", "DROP TABLE node",
                    "CREATE TABLE more (n)", "PRAGMA user_version = 7", f"ATTACH DATABASE '{(self.kb / 'other').as_posix()}' AS o",
                    "SELECT 1; DELETE FROM node", "SELECT 1; SELECT 2"):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                store.select_ids(sql, 10)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertFalse((self.kb / "other").exists())


if __name__ == "__main__":
    unittest.main()
