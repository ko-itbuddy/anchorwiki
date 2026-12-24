"""Every rule of the stored tables has a name, and every name has a sentence for a person."""

from __future__ import annotations

import re
import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.domain import faults  # noqa: E402
from kagkit.adapters.store.tables import CORE_TABLES  # noqa: E402

VOCAB = ("evidence_kind", "node_type", "rel", "concept_rel", "origin", "confidence", "verdict")
NODE = {"id": "fn.a", "type": "t", "label": "a", "summary": "", "attrs_json": "{}", "origin": "extract", "confidence": "heuristic"}
SOURCE = {"name": "app", "kind": "k", "location": ".", "settings_json": "{}"}
CONCEPT = {"key": "order", "phrase": "order", "confidence": "heuristic"}
TERM = {"term": "order", "concept": 3, "origin": "agent", "evidence": "", "confidence": "heuristic"}
REVIEW = {"item": 1, "round": 1, "verdict": "pass", "row_sha256": "a" * 64, "reason": "", "reviewer_checklist_version": "1", "reviewed_at": "now"}
EDGE = {"src": 1, "rel": "r", "dst": 2, "origin": "extract", "confidence": "heuristic"}
EVIDENCE = {"item": 1, "seq": 1, "kind": "k", "source": 4, "locator_json": "{}", "anchor_json": "{}"}
REFUSED = [
    ("node", NODE, {"id": "a|b"}, "key_form"), ("node", NODE, {"id": "a\nb"}, "key_form"), ("source", SOURCE, {"name": "a\rb"}, "key_form"),
    ("concept", CONCEPT, {"key": " \t"}, "key_empty"), ("node", NODE, {"origin": "agent", "confidence": "tool-checked"}, "tool_checked_by_tool"),
    ("concept", CONCEPT, {"key": "x", "confidence": "tool-checked"}, "tool_checked_by_tool"), ("edge_row", EDGE, {"dst": 1}, "to_itself"),
    ("evidence_row", EVIDENCE, {"seq": 0}, "count_from_one"), ("review_row", REVIEW, {"round": 0}, "count_from_one"),
    ("review_row", REVIEW, {"row_sha256": "A" * 64}, "review_hash"), ("review_row", REVIEW, {"row_sha256": "a" * 63}, "review_hash"),
    ("term_row", TERM, {"term": "Order"}, "word_small"), ("node", NODE, {"id": "x", "attrs_json": "[]"}, "json_form"),
    ("evidence_row", EVIDENCE, {"locator_json": "{"}, "json_form"), ("node", NODE, {"id": "fn.b"}, "same_name"),
    ("node", NODE, {"id": "x", "uid": 1}, "same_number"), ("node", NODE, {"id": "x", "label": None}, "missing"),
    ("node", NODE, {"id": "x", "uid": "one"}, "wrong_kind"), ("evidence_row", EVIDENCE, {"item": 4}, "not_reviewable"),
    ("review_row", REVIEW, {"item": 4}, "not_reviewable"),
]
AS_READ = {"edge_row": {"src": "fn.a", "dst": "fn.b"}, "evidence_row": {"row_key": "node:fn.a", "source": "app"}, "review_row": {"row_key": "node:fn.a"}, "term_row": {"concept": "order"}}


class FaultsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = self.enterContext(closing(sqlite3.connect(":memory:")))
        for name in VOCAB:
            self.conn.execute(f"CREATE TABLE vocab_{name} (key TEXT PRIMARY KEY)")
        for statement in CORE_TABLES:
            self.conn.execute(statement)
        for uid, table, row in ((1, "node", NODE), (2, "node", NODE | {"id": "fn.b"}), (3, "concept", CONCEPT), (4, "source", SOURCE)):
            self.put(table, {"uid": uid, **row})

    def put(self, table: str, row: dict) -> None:
        self.conn.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})", tuple(row.values()))

    def test_what_sqlite_refuses_is_told_by_the_sentence_of_its_rule(self) -> None:
        for table, good, change, rule in REFUSED:
            with self.subTest(table, **{k: str(v) for k, v in change.items()}), self.assertRaises(sqlite3.IntegrityError) as caught:
                self.put(table, good | change)
            row = good | change | AS_READ.get(table, {})
            told = faults.of_sqlite(caught.exception.sqlite_errorname, str(caught.exception), table.removesuffix("_row"), row, {"small": "order"})
            begins = faults.SAYS[rule].split("{", 2)
            self.assertIn(re.split(r"\{\w+(?:!r)?\}", faults.SAYS[rule])[1].strip(": "), told, begins)

    def test_every_rule_of_the_tables_has_a_sentence(self) -> None:
        text = "\n".join(CORE_TABLES)
        named = set(re.findall(r"CONSTRAINT (\w+) CHECK", text)) | set(re.findall(r"RAISE\(ABORT, '(\w+)'\)", text))
        self.assertEqual({n for n in named if not n.endswith("_json")} - set(faults.SAYS), set())
        self.assertEqual(re.findall(r"(?<!_json )(?<!\w )CHECK \((?!elsewhere)[^\n]*", text), [], "a CHECK without a name says nothing to a person")

    def test_the_number_of_a_row_stays(self) -> None:
        with self.assertRaisesRegex(sqlite3.IntegrityError, "number_stays"):
            self.conn.execute("UPDATE node SET uid = 9 WHERE uid = 1")

    def test_at_most_twenty_are_told_and_how_many_more(self) -> None:
        self.assertEqual(faults.RowsRefused(["a"] * 23).faults, ["a"] * 20 + ["3 more"])


if __name__ == "__main__":
    unittest.main()
