"""A row that breaks a rule is refused with one sentence that names the row, what is wrong and what may stand there."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from kagkit.domain.faults import SHOWN, RowsRefused  # noqa: E402
from kagkit.domain.model import REVIEWABLE_TABLES, Rows  # noqa: E402
from kagkit.domain.record_date import RowTimes  # noqa: E402
from kagkit.domain.row_hash import row_key_for_row  # noqa: E402
from kagkit.domain.row_time import TIMED_TABLES  # noqa: E402
from kagkit.domain.validator import validate_rows  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
A, B = "fn.app/a.py::one", "fn.app/b.py::two"
DRAWN = {"origin": "extract", "confidence": "heuristic"}
GOOD = {
    "source": [{"name": "app", "kind": "code", "location": ".", "main_branch": "main", "settings_json": "{}"}],
    "node": [{"id": i, "type": "function", "label": i, "summary": "", "attrs_json": '{"path": "a.py", "symbol": "one"}', **DRAWN} for i in (A, B)],
    "edge": [{"src": A, "rel": "calls", "dst": B, **DRAWN}],
    "evidence": [{"row_key": f"node:{A}", "seq": 1, "kind": "code", "source": "app", "locator_json": "{}", "anchor_json": "{}"}],
    "chunk": [{"chunk_id": "app#1", "source": "app", "locator_json": "{}", "anchor_json": "{}", "parent_id": None, "text": "words"}],
    "chunk_node": [{"chunk_id": "app#1", "node_id": A, **DRAWN}],
    "concept": [{"key": k, "phrase": k, "confidence": "heuristic"} for k in ("a spare one", "order")],
    "term": [{"term": "order", "concept": "order", "origin": "agent", "evidence": "", "confidence": "heuristic"}],
    "node_concept": [{"node_id": A, "concept": "order", "evidence": "", "confidence": "heuristic"}],
    "review": [{"row_key": f"node:{A}", "round": 1, "verdict": "pass", "row_sha256": "a" * 64, "reason": "", "reviewer_checklist_version": "1",
                "reviewed_at": "2026-12-01T00:00:00+00:00"}],
}
KINDS, TYPES, RELS = (", ".join(sorted(x)) for x in (PACK.evidence_kinds, PACK.node_types, PACK.rels))
NOT_HERE = "is not in this knowledge base. Add it first, or correct the name."
PROBES = [
    ("source", {"kind": "nokind"}, f"Source app: 'nokind' is no kind of source of this knowledge base. Allowed: {KINDS}."),
    ("node", {"type": "nosuch"}, f"Row {A}: 'nosuch' is no type of this knowledge base. Allowed: {TYPES}."),
    ("node", {"attrs_json": '{"path": "a.py", "symbol": "one", "colour": "red"}'}, f"Row {A}: unknown field 'colour' for node type 'function'."),
    ("node", {"attrs_json": '{"path": "a.py"}'}, f"Row {A}: missing required field 'symbol' for node type 'function'."),
    ("node", {"origin": "me"}, f"Row {A}: 'me' is no origin of this knowledge base. Allowed: agent, extract, owner."),
    ("node", {"confidence": "sure"}, f"Row {A}: 'sure' is no confidence of this knowledge base. Allowed: confirmed, heuristic, tool-checked."),
    ("node", {"origin": "agent", "confidence": "tool-checked"}, f"Row {A}: only a row that a tool wrote can be 'tool-checked'. Use 'heuristic'."),
    ("edge", {"dst": A}, f"Relation {A} -> calls -> {A}: a relation cannot lead from a row to itself."),
    ("edge", {"rel": "eats"}, f"Relation {A} -> eats -> {B}: 'eats' is no relation of this knowledge base. Allowed: {RELS}."),
    ("edge", {"dst": "fn.none"}, f"Relation {A} -> calls -> fn.none: the row 'fn.none' {NOT_HERE}"),
    ("evidence", {"row_key": "node:fn.none"}, f"Evidence 1 of node:fn.none: the row 'node:fn.none' {NOT_HERE}"),
    ("evidence", {"row_key": "source:app"}, "Evidence 1 of source:app: a source has neither evidence nor reviews. Name the row that the source supports."),
    ("evidence", {"source": "none"}, f"Evidence 1 of node:{A}: the source 'none' {NOT_HERE}"),
    ("evidence", {"kind": "nokind"}, f"Evidence 1 of node:{A}: 'nokind' is no kind of source of this knowledge base. Allowed: {KINDS}."),
    ("evidence", {"seq": 0}, f"Evidence 0 of node:{A}: the count begins at 1."),
    ("chunk", {"parent_id": "none"}, f"Passage app#1: the passage 'none' {NOT_HERE}"),
    ("chunk", {"source": "none"}, f"Passage app#1: the source 'none' {NOT_HERE}"),
    ("chunk_node", {"node_id": "fn.none"}, f"Link of passage app#1 to fn.none: the row 'fn.none' {NOT_HERE}"),
    ("chunk_node", {"chunk_id": "none"}, f"Link of passage none to {A}: the passage 'none' {NOT_HERE}"),
    ("concept", {"key": "\t"}, "Concept \t: the name is empty."),
    ("term", {"term": "Order"}, "Search word Order for order: search words are kept in small letters. Write 'order'."),
    ("term", {"term": "ÄRGER"}, "Search word ÄRGER for order: search words are kept in small letters. Write 'ärger'."),
    ("term", {"concept": "none"}, f"Search word order for none: the concept 'none' {NOT_HERE}"),
    ("node_concept", {"concept": "none"}, f"Concept none on {A}: the concept 'none' {NOT_HERE}"),
    ("node_concept", {"confidence": "tool-checked"}, f"Concept order on {A}: only a row that a tool wrote can be 'tool-checked'. Use 'heuristic'."),
    ("review", {"row_sha256": "A" * 64}, f"Review 1 of node:{A}: the hash of the reviewed text is not 64 characters of 0-9 and a-f. Write reviews with scripts/review.py."),
    ("review", {"verdict": "maybe"}, f"Review 1 of node:{A}: 'maybe' is no verdict of this knowledge base. Allowed: pass, refuted, unresolved."),
    ("review", {"round": 0}, f"Review 0 of node:{A}: the count begins at 1."),
    ("review", {"row_key": "node:fn.none"}, f"Review 1 of node:fn.none: the row 'node:fn.none' {NOT_HERE}"),
]


def rows_with(table: str, **change) -> Rows:
    rows = Rows()
    for name, given in GOOD.items():
        rows.set_table(name, [dict(r) for r in given])
    rows.set_table(table, [dict(rows.table(table)[0], **change), *rows.table(table)[1:]])
    return rows


class RowsRefusedTest(unittest.TestCase):
    def setUp(self) -> None:
        self.maxDiff = None
        self.store = SqliteStore(str(Path(self.enterContext(tempfile.TemporaryDirectory())) / "kb.db"))

    def told(self, rows: Rows) -> list[str]:
        with self.assertRaises(RowsRefused) as caught:
            self.store.rebuild(rows, PACK, "x")
        self.assertFalse(list(self.store.db_path.parent.iterdir()), "nothing stays behind")
        return caught.exception.faults

    def test_good_rows_go_in(self) -> None:
        self.assertEqual(validate_rows(rows_with("node"), PACK), [])
        self.store.rebuild(rows_with("node"), PACK, "x")

    def test_every_kind_of_row_takes_what_hangs_on_it(self) -> None:
        """Evidence, reviews and times; a search word and a concept link hang on their concept."""
        rows = rows_with("node")
        rows.set_table("concept_rel", [{"src": "a spare one", "rel": "isA", "dst": "order", "evidence": "", "confidence": "heuristic"}])
        kinds = sorted(REVIEWABLE_TABLES)
        keys = [row_key_for_row(table, rows.table(table)[0]) for table in kinds]
        for name in ("evidence", "review"):
            rows.set_table(name, [dict(GOOD[name][0], row_key=key) for key in keys])
        timed = {row_key_for_row(table, row): ["2026-02-03T04:05:06+00:00", None, False] for table in TIMED_TABLES for row in rows.table(table)}
        self.store.rebuild(rows, PACK, "x", dates=RowTimes("2026-01-01", timed))
        back = self.store.load_all()
        for name in ("evidence", "review"):
            self.assertEqual(sorted(r["row_key"] for r in back.table(name)), sorted(keys), name)
        self.assertEqual(self.store.row_times(timed).rows, timed)

    def test_every_rule_is_told_in_one_sentence(self) -> None:
        for table, change, sentence in PROBES:
            with self.subTest(table, **change):
                rows = rows_with(table, **change)
                self.assertEqual(self.told(rows), [sentence])
                self.assertTrue(validate_rows(rows, PACK), "the commands that check without a database refuse the same")

    def test_rows_that_name_what_is_not_there_are_not_said_to_be_twice(self) -> None:
        """A store has no number for what is not there, so two such rows look alike to it."""
        rows = rows_with("node")
        for table, column, gone in (("review", "row_key", ("node:fn.none", "node:fn.gone")), ("evidence", "row_key", ("node:fn.none", "node:fn.gone")),
                                    ("edge", "dst", ("fn.none", "fn.gone")), ("term", "concept", ("none", "gone"))):
            rows.set_table(table, [dict(rows.table(table)[0], **{column: name}) for name in gone])
        rows.set_table("edge", [*rows.table("edge"), dict(rows.table("edge")[0], src="fn.none", dst="fn.gone")])  # not "to itself"
        self.assertEqual(sorted(self.told(rows)), sorted([
            *(f"Relation fn.none -> calls -> fn.gone: the row {name!r} {NOT_HERE}" for name in ("fn.none", "fn.gone")),
            *(f"{said} the row 'node:{name}' {NOT_HERE}" for name in ("fn.none", "fn.gone") for said in (f"Review 1 of node:{name}:", f"Evidence 1 of node:{name}:")),
            *(f"Relation {A} -> calls -> {name}: the row {name!r} {NOT_HERE}" for name in ("fn.none", "fn.gone")),
            *(f"Search word order for {name}: the concept {name!r} {NOT_HERE}" for name in ("none", "gone")),
        ]))

    def test_all_faults_are_told_at_once_and_none_that_only_follows(self) -> None:
        rows = rows_with("node", attrs_json="[]")  # the first row is refused, and with it everything that refers to it
        rows.set_table("term", [dict(rows.table("term")[0], term=f"WORD{n}") for n in range(SHOWN + 5)])
        told = self.told(rows)
        self.assertEqual((len(told), told[0], told[-1]), (SHOWN + 1, f"Row {A}: attrs_json must be a JSON object.", "6 more"))


if __name__ == "__main__":
    unittest.main()
