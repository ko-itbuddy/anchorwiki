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
from kagkit.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from scripts import build as build_cli  # noqa: E402
from tests.test_groups_store import GroupCase  # noqa: E402

# Name -> columns in their order, each with its type as SQLite tells it. FTS5 gives the columns of its own tables none.
VIEWS = {
    "chunk": "uid INTEGER, chunk_id TEXT, source TEXT, locator_json TEXT, anchor_json TEXT, parent_id TEXT, text TEXT",
    "chunk_node": "uid INTEGER, chunk_id TEXT, node_id TEXT, origin TEXT, confidence TEXT",
    "concept_rel": "uid INTEGER, src TEXT, rel TEXT, dst TEXT, evidence TEXT, confidence TEXT",
    "edge": "uid INTEGER, src TEXT, rel TEXT, dst TEXT, origin TEXT, confidence TEXT, attrs_json TEXT",
    "evidence": "uid INTEGER, row_key TEXT, seq INTEGER, kind TEXT, source TEXT, locator_json TEXT, anchor_json TEXT",
    "former_name": "uid INTEGER, name TEXT, node TEXT",
    "node_concept": "uid INTEGER, node_id TEXT, concept TEXT, evidence TEXT, confidence TEXT",
    "review": "uid INTEGER, row_key TEXT, round INTEGER, verdict TEXT, row_sha256 TEXT, reason TEXT, reviewer_checklist_version TEXT, reviewed_at TEXT",
    "term": "uid INTEGER, term TEXT, concept TEXT, origin TEXT, evidence TEXT, confidence TEXT",
}
TABLES = {
    "build_info": "key TEXT, value TEXT",
    "chunk_fts": "title, body, chunk_fts, rank",
    "chunk_fts_config": "k, v",
    "chunk_fts_data": "id INTEGER, block BLOB",
    "chunk_fts_docsize": "id INTEGER, sz BLOB",
    "chunk_fts_idx": "segid, term, pgno",
    "chunk_fts_key": "docid INTEGER, chunk_id TEXT, document INTEGER",
    "chunk_node_row": "uid INTEGER, chunk INTEGER, node INTEGER, origin TEXT, confidence TEXT",
    "chunk_node_rule": "chunk_id TEXT, node_id TEXT, matched_literal TEXT",
    "chunk_row": "uid INTEGER, chunk_id TEXT, source INTEGER, locator_json TEXT, anchor_json TEXT, parent INTEGER, text TEXT",
    "concept": "uid INTEGER, key TEXT, phrase TEXT, confidence TEXT",
    "concept_name": "name TEXT, concept TEXT",
    "concept_rel_row": "uid INTEGER, src INTEGER, rel TEXT, dst INTEGER, evidence TEXT, confidence TEXT",
    "document": "no INTEGER, path TEXT",
    "document_letters": "letters TEXT, document INTEGER",
    "edge_row": "uid INTEGER, src INTEGER, rel TEXT, dst INTEGER, origin TEXT, confidence TEXT, attrs_json TEXT",
    "evidence_row": "uid INTEGER, item INTEGER, seq INTEGER, kind TEXT, source INTEGER, locator_json TEXT, anchor_json TEXT",
    "former_name_row": "uid INTEGER, name TEXT, node INTEGER",
    "group_member": "grp TEXT, no INTEGER",
    "group_row": "no INTEGER, id TEXT, words INTEGER",
    "group_size": "grp TEXT, members INTEGER",
    "group_word": "word TEXT, no INTEGER",
    "item": "uid INTEGER, row_key TEXT",
    "known_word": "no INTEGER, word TEXT, pairs INTEGER",
    "node": "uid INTEGER, id TEXT, type TEXT, label TEXT, summary TEXT, attrs_json TEXT, origin TEXT, confidence TEXT",
    "node_attr": "field TEXT, node_id TEXT, val ANY",
    "node_concept_row": "uid INTEGER, node INTEGER, concept INTEGER, evidence TEXT, confidence TEXT",
    "node_fts": "id_tokens, label, summary, words, node_fts, rank",
    "node_fts_config": "k, v",
    "node_fts_data": "id INTEGER, block BLOB",
    "node_fts_docsize": "id INTEGER, sz BLOB",
    "node_fts_idx": "segid, term, pgno",
    "node_fts_key": "docid INTEGER, id TEXT",
    "node_name": "name TEXT, node_id TEXT",
    "node_review": "node_id TEXT, verdict TEXT",
    "node_source": "source TEXT, node_id TEXT",
    "review_row": "uid INTEGER, item INTEGER, round INTEGER, verdict TEXT, row_sha256 TEXT, reason TEXT, reviewer_checklist_version TEXT, reviewed_at TEXT",
    "row_time": "uid INTEGER, created_at TEXT, updated_at TEXT, elsewhere INTEGER",
    "said_fts": "words, said_fts, rank",
    "said_fts_config": "k, v",
    "said_fts_data": "id INTEGER, block BLOB",
    "said_fts_docsize": "id INTEGER, sz BLOB",
    "said_fts_idx": "segid, term, pgno",
    "schema_migration": "uid INTEGER, version TEXT, pack TEXT, applied_at TEXT, sha256 TEXT",
    "source": "uid INTEGER, name TEXT, kind TEXT, location TEXT, main_branch TEXT, settings_json TEXT",
    "syncing": "n INTEGER",
    "term_row": "uid INTEGER, term TEXT, concept INTEGER, origin TEXT, evidence TEXT, confidence TEXT",
    "term_rule": "term TEXT, node_id TEXT, rule_kind TEXT",
    "vocab_concept_rel": "key TEXT",
    "vocab_confidence": "key TEXT",
    "vocab_evidence_kind": "key TEXT, adapter TEXT, locator_schema_json TEXT",
    "vocab_evidence_type": "kind TEXT, node_type TEXT",
    "vocab_node_type": "key TEXT, label_ko TEXT, fields_json TEXT, original TEXT",
    "vocab_origin": "key TEXT",
    "vocab_rel": "key TEXT, label_ko TEXT, src_types_json TEXT, dst_types_json TEXT",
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
        self.assertEqual((SqliteStore.__module__, SqliteStore.__qualname__), ("kagkit.adapters.store.sqlite_store", "SqliteStore"))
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
