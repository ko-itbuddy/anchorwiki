"""Every rule for a row stands here once: what breaks it, and the sentence for a person. Two look at a row and say the same: Pydantic at what
comes in (`RowChecks`), SQLite at all rows together (`faults_of`). All values are invented."""

from __future__ import annotations

import json
import re
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.checks import RowChecks  # noqa: E402
from gungye_wiki.adapters.store.models import STORED  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, faults_of, refusal_of  # noqa: E402
from gungye_wiki.application.gateway import apply_gateway_changes  # noqa: E402
from gungye_wiki.domain.faults import SAYS, RowsRefused, in_words, of_sqlite  # noqa: E402
from gungye_wiki.domain.layer_rules import check_module_imports  # noqa: E402
from gungye_wiki.domain.model import REVIEWABLE_TABLES, Change, Rows, normalize_row  # noqa: E402
from gungye_wiki.domain.pack_schema import FieldSpec, NodeTypeSpec, RelSpec  # noqa: E402
from gungye_wiki.domain.record_date import RowTimes  # noqa: E402
from gungye_wiki.domain.row_hash import row_key_for_row  # noqa: E402
from gungye_wiki.domain.row_time import TIMED_TABLES  # noqa: E402
from gungye_wiki.domain.row_uids import key_of  # noqa: E402
from gungye_wiki.domain.stored_tables import with_parents  # noqa: E402
from scripts import add_source, init, record  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from tests.made_tables import make  # noqa: E402
from tests.old_form import commit  # noqa: E402
from tests.test_keys_stay_hidden import INVENTED  # noqa: E402
from tests.test_peers import run  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
FIELDS = {"a.b": "text", 'q"q': "int?", "it's": "date?", "a b": "float?", "[0]": "bool?", "model_config": "int?", "copy": "int?", "_a": "int?"}
# Names that a path of JSON would read otherwise, and names that a class of Python has for itself.
PACK = replace(
    PACK, node_types={**PACK.node_types, "thing": NodeTypeSpec("thing", "x", {n: FieldSpec.parse(n, t) for n, t in FIELDS.items()}), "bare": NodeTypeSpec("bare", "x")},
    rels={**PACK.rels, "paired": RelSpec("paired", "x", ("function", "bare"), ("function", "bare"), pairs={("function", "bare"): "", ("bare", "function"): ""})})
A, B = "fn.app/a.py::one", "fn.app/b.py::two"
DRAWN = {"origin": "extract", "confidence": "heuristic"}
GOOD: dict[str, list[dict[str, Any]]] = {
    "source": [{"name": "app", "kind": "code", "location": ".", "main_branch": "main", "settings_json": "{}"}],
    "node": [{"id": i, "type": "function", "label": i, "summary": "", "attrs_json": '{"path": "a.py", "symbol": "one"}', **DRAWN} for i in (A, B)],
    "edge": [{"src": A, "rel": "calls", "dst": B, **DRAWN}],
    "evidence": [{"row_key": f"node:{A}", "seq": 1, "kind": "code", "source": "app", "locator_json": "{}", "anchor_json": "{}"}],
    "chunk": [{"chunk_id": "app#1", "source": "app", "locator_json": "{}", "anchor_json": "{}", "parent_id": None, "text": "words"}],
    "chunk_node": [{"chunk_id": "app#1", "node_id": A, **DRAWN}],
    "concept": [{"key": k, "phrase": k, "confidence": "heuristic"} for k in ("a blank one", "a spare one", "order")],
    "term": [{"term": "order", "concept": "order", "origin": "agent", "evidence": "", "confidence": "heuristic"}],
    "concept_rel": [{"src": "a spare one", "rel": "isA", "dst": "order", "evidence": "", "confidence": "heuristic"}],
    "node_concept": [{"node_id": A, "concept": "order", "evidence": "", "confidence": "heuristic"}],
    "review": [{"row_key": f"node:{A}", "round": 1, "verdict": "pass", "row_sha256": "a" * 64, "reason": "", "reviewer_checklist_version": "1",
                "reviewed_at": "2026-12-01T00:00:00+00:00"}],
    "schema_migration": [{"version": "1", "pack": "x", "applied_at": "x", "sha256": "x"}],
    "former_name": [{"name": "fn.old", "node": A}],
}
KINDS, TYPES, RELS = (", ".join(sorted(x)) for x in (PACK.evidence_kinds, PACK.node_types, PACK.rels))
ORIGINS, SURE = "agent, extract, owner", "confirmed, heuristic, tool-checked"
BY_TOOL = "only a row that a tool wrote can be 'tool-checked'. Use 'heuristic'."
NO_NAME = "'|' and line breaks cannot stand in a name, because names are joined with '|'."
NOT_HERE = "is not in this knowledge base. Add it first, or correct the name."
CONCEPT_RELS, NEW_LINE = ", ".join(sorted(PACK.all_concept_rels())), "a\nb"
NAMED = {
    "node": f"Row {A}", "edge": f"Relation {A} -> calls -> {B}", "chunk_node": f"Link of passage app#1 to {A}", "concept": "Concept a blank one",
    "concept_rel": "Relation a spare one -> isA -> order of concepts", "term": "Search word order for order", "node_concept": f"Concept order on {A}",
}
KIND, FORM = "a value has the wrong kind", "is not valid JSON of the kind that belongs there."
NO_OBJECT = ("[]", "[1]", "null", "5", '"x"')
OF_ONE_ROW: list[tuple[str, dict[str, Any], str]] = [  # Pydantic and SQLite refuse it in the same words
    ("source", {"kind": "nokind"}, f"Source app: 'nokind' is no kind of source of this knowledge base. Allowed: {KINDS}."),
    ("node", {"attrs_json": '{"path": "a.py", "symbol": "one", "colour": "red"}'}, f"Row {A}: unknown field 'colour' for node type 'function'."),
    ("node", {"attrs_json": '{"path": "a.py"}'}, f"Row {A}: missing required field 'symbol' for node type 'function'."),
    ("edge", {"dst": A}, f"Relation {A} -> calls -> {A}: a relation cannot lead from a row to itself."),
    ("edge", {"rel": "eats"}, f"Relation {A} -> eats -> {B}: 'eats' is no relation of this knowledge base. Allowed: {RELS}."),
    ("evidence", {"kind": "nokind"}, f"Evidence 1 of node:{A}: 'nokind' is no kind of source of this knowledge base. Allowed: {KINDS}."),
    ("evidence", {"seq": 0}, f"Evidence 0 of node:{A}: the count begins at 1."),
    ("concept", {"key": "\t"}, "Concept \t: the name is empty."),
    ("term", {"term": "Order"}, "Search word Order for order: search words are kept in small letters. Write 'order'."),
    ("term", {"term": "ÄRGER"}, "Search word ÄRGER for order: search words are kept in small letters. Write 'ärger'."),
    ("review", {"row_sha256": "A" * 64}, f"Review 1 of node:{A}: the hash of the reviewed text is not 64 characters of 0-9 and a-f. Write reviews with scripts/review.py."),
    ("review", {"verdict": "maybe"}, f"Review 1 of node:{A}: 'maybe' is no verdict of this knowledge base. Allowed: pass, refuted, unresolved."),
    ("review", {"round": 0}, f"Review 0 of node:{A}: the count begins at 1."),
    ("edge", {"rel": "a|b"}, f"Relation {A} -> a|b -> {B}: 'a|b' is no relation of this knowledge base. Allowed: {RELS}."),
    ("concept_rel", {"rel": "a|b"}, f"Relation a spare one -> a|b -> order of concepts: 'a|b' is no relation of this knowledge base. Allowed: {CONCEPT_RELS}."),
    ("concept_rel", {"rel": "eats"}, f"Relation a spare one -> eats -> order of concepts: 'eats' is no relation of this knowledge base. Allowed: {CONCEPT_RELS}."),
    *((table, {"origin": "me"}, f"{said}: 'me' is no origin of this knowledge base. Allowed: {ORIGINS}.") for table, said in NAMED.items() if "origin" in GOOD[table][0]),
    *((table, {"confidence": "sure"}, f"{said}: 'sure' is no confidence of this knowledge base. Allowed: {SURE}.") for table, said in NAMED.items()),
    *((table, {"confidence": "tool-checked", **({"origin": "agent"} if "origin" in GOOD[table][0] else {})}, f"{said}: {BY_TOOL}") for table, said in NAMED.items()),
    ("review", {"row_sha256": "a" * 64 + "\0b"}, f"Review 1 of node:{A}: the hash of the reviewed text is not 64 characters of 0-9 and a-f. Write reviews with scripts/review.py."),
    *(("concept", {"key": blank}, f"Concept {blank}: the name is empty.") for blank in ("", " \u3000", "\xa0", "\x0b\x0c", "\x1f")),
    ("node", {"label": None}, f"Row {A}: label is empty."),
    *(("source", {"settings_json": text}, f"Source app: settings_json {FORM}") for text in NO_OBJECT),
    *((table, {column: text}, f"{said}: {column} {FORM}") for table, said in (("evidence", f"Evidence 1 of node:{A}"), ("chunk", "Passage app#1"))
      for column in ("locator_json", "anchor_json") for text in NO_OBJECT),
    ("node", {"type": "nosuch"}, f"Row {A}: 'nosuch' is no type of this knowledge base. Allowed: {TYPES}."),
    *(("node", {"type": "thing", "attrs_json": json.dumps({"a.b": "x"} | cast(dict[str, Any], wrong))}, f"Row {A}: {said}.") for wrong, said in (
        ({"a.b": 1}, "field 'a.b' on 'thing': expected text, got int"), ({"a.b": None}, "field 'a.b' on 'thing': cannot be null"),
        ({"a": {"b": "x"}}, "unknown field 'a' for node type 'thing'"),
        ({'q"q': True}, "field 'q\"q' on 'thing': expected int, got bool"), ({'q"q': 1.0}, "field 'q\"q' on 'thing': expected int, got float"),
        ({"a b": "1"}, "field 'a b' on 'thing': expected float, got str"), ({"[0]": 1}, "field '[0]' on 'thing': expected bool, got int"),
        ({"model_config": "1"}, "field 'model_config' on 'thing': expected int, got str"), ({"_a": "1"}, "field '_a' on 'thing': expected int, got str"),
        ({"field_0": 1}, "unknown field 'field_0' for node type 'thing'"),
        ({'q"q': 2 ** 63}, "field 'q\"q' on 'thing': does not fit in 64 bits"), ({"a b": 10 ** 400}, "field 'a b' on 'thing': does not fit in 64 bits"),
        *(({"it's": day}, f"field \"it's\" on 'thing': expected date YYYY-MM-DD, got {day!r}") for day in (
            "2026-1-02", "2026-01-02\0", "20260105", "2026-01-05\n", "x2026-01-05", "2026-01-05T00:00:00Z", "２026-01-05", "", 20260105)))),
    ("node", {"type": "bare"}, f"Row {A}: unknown field 'path' for node type 'bare'; unknown field 'symbol' for node type 'bare'."),
]
WITH_OTHERS: list[tuple[str, dict[str, Any], str]] = [  # a row alone does not tell it: SQLite refuses it
    ("edge", {"dst": "fn.none"}, f"Relation {A} -> calls -> fn.none: the row 'fn.none' {NOT_HERE}"),
    ("evidence", {"row_key": "node:fn.none"}, f"Evidence 1 of node:fn.none: the row 'node:fn.none' {NOT_HERE}"),
    ("evidence", {"row_key": "source:app"}, "Evidence 1 of source:app: a source has neither evidence nor reviews. Name the row that the source supports."),
    ("evidence", {"source": "none"}, f"Evidence 1 of node:{A}: the source 'none' {NOT_HERE}"),
    ("chunk", {"parent_id": "none"}, f"Passage app#1: the passage 'none' {NOT_HERE}"),
    ("chunk", {"source": "none"}, f"Passage app#1: the source 'none' {NOT_HERE}"),
    ("chunk_node", {"node_id": "fn.none"}, f"Link of passage app#1 to fn.none: the row 'fn.none' {NOT_HERE}"),
    ("chunk_node", {"chunk_id": "none"}, f"Link of passage none to {A}: the passage 'none' {NOT_HERE}"),
    ("term", {"concept": "none"}, f"Search word order for none: the concept 'none' {NOT_HERE}"),
    ("node_concept", {"concept": "none"}, f"Concept none on {A}: the concept 'none' {NOT_HERE}"),
    ("review", {"row_key": "node:fn.none"}, f"Review 1 of node:fn.none: the row 'node:fn.none' {NOT_HERE}"),
    ("edge", {"src": "a|b"}, f"Relation a|b -> calls -> {B}: the row 'a|b' {NOT_HERE}"),
    ("edge", {"dst": "a\nb"}, f"Relation {A} -> calls -> a\\nb: the row {NEW_LINE!r} {NOT_HERE}"),
    ("chunk_node", {"node_id": "a|b"}, f"Link of passage app#1 to a|b: the row 'a|b' {NOT_HERE}"),
    ("term", {"concept": "a|b"}, f"Search word order for a|b: the concept 'a|b' {NOT_HERE}"),
    ("node_concept", {"node_id": "a|b"}, f"Concept order on a|b: the row 'a|b' {NOT_HERE}"),
    ("edge", {"src": "fn.none"}, f"Relation fn.none -> calls -> {B}: the row 'fn.none' {NOT_HERE}"),
    ("concept_rel", {"src": "none"}, f"Relation none -> isA -> order of concepts: the concept 'none' {NOT_HERE}"),
    ("concept_rel", {"dst": "none"}, f"Relation a spare one -> isA -> none of concepts: the concept 'none' {NOT_HERE}"),
    ("node_concept", {"node_id": "fn.none"}, f"Concept order on fn.none: the row 'fn.none' {NOT_HERE}"),
    ("evidence", {"kind": "minutes"}, f"Evidence 1 of node:{A}: evidence of the kind 'minutes' cannot support a 'function'."),
    ("evidence", {"row_key": "review:1"}, f"Evidence 1 of review:1: the row 'review:1' {NOT_HERE}"),
    ("evidence", {"row_key": "chunk:app#1"}, f"Evidence 1 of chunk:app#1: the row 'chunk:app#1' {NOT_HERE}"),
    ("review", {"row_key": "source:app"}, "Review 1 of source:app: a source has neither evidence nor reviews. Name the row that the source supports."),
]
ONLY_COMING_IN: list[tuple[str, dict[str, Any], str]] = [  # SQLite makes a text of a number, takes a passage whose text is not here, and looks into no place
    *(("node", {"label": value}, f"Row {A}: {KIND} (node.label must be text, got {type(value).__name__}).") for value in (5, 1.5, True, ["x"])),
    *(("evidence", {"seq": value}, f"{KIND} (evidence.seq must be int, got {type(value).__name__}).") for value in ("1", True, 1.0)),
    ("chunk", {"text": None}, "Passage app#1: text is empty."), ("source", {"more": "x"}, "table source has unknown column(s): ['more']"),
    *((table, {column: json.dumps(value)}, f"{KIND} (Python int too large to convert to SQLite INTEGER).") for table, column in (
        ("source", "settings_json"), ("evidence", "locator_json"), ("evidence", "anchor_json"), ("chunk", "locator_json"), ("chunk", "anchor_json"))
      for value in ({"line": 2 ** 63}, {"more": -(2 ** 63) - 1}, {"a": [{"b": 10 ** 400}]})),
    ("node", {"uid": 5}, "table node has unknown column(s): ['uid']"),
    *(("source", {"settings_json": text}, f"settings_json {FORM}") for text in ("", "{", "{'a': 1}", '{"a": NaN}', '{"a": 1e999}', {"a": float("inf")})),
]
OUTSIDE = ("/etc/x", "../x", "a/../../x", "a\\..\\x", "C:\\x", "..")
TAKEN: list[tuple[str, dict[str, Any]]] = [
    *((table, {}) for table in GOOD), ("source", {"main_branch": None}), ("source", {"name": ""}),
    ("node", {"id": ""}), ("node", {"label": "a|b\nc\0"}), ("node", {"confidence": "tool-checked"}), ("node", {"type": "bare", "attrs_json": "{}"}),
    ("node", {"attrs_json": '{"path": "x", "symbol": "y", "symbol": "z"}'}), *(("term", {"term": word}) for word in ("ärger", "말", "ß")), ("concept_rel", {"src": "order"}),
    ("evidence", {"seq": 2 ** 63 - 1}), ("evidence", {"locator_json": {"doc_id": 5, "other": [1]}}), ("evidence", {"locator_json": {"path": None}}),
    ("evidence", {"locator_json": {"path": ["../x"]}}), ("chunk", {"locator_json": {"title": "../x"}}), ("review", {"reviewer_checklist_version": ""}),
    *(("node", {"type": "thing", "attrs_json": {"a.b": "x", name: value}}) for name, values in {
        "a.b": ("", INVENTED), 'q"q': (None, 0, -5, 2 ** 63 - 1), "a b": (None, 1, 1.5, 1e300), "[0]": (None, True, False), "it's": (None, "2026-01-05", "2026-99-99"), "model_config": (1,), "_a": (1,),
    }.items() for value in values),
]


def rows_with(table: str, **change) -> Rows:
    rows = Rows()
    for name, given in GOOD.items():
        rows.set_table(name, [dict(r) for r in given])
    if table == "node" and "type" in change:  # what joins a row or proves it asks for its type
        rows.set_table("edge", [])
        rows.set_table("evidence", [])
    rows.set_table(table, [dict(rows.table(table)[0], **change), *rows.table(table)[1:]])
    return rows


class RecordConnectionTest(unittest.TestCase):
    def test_connection_password_is_refused_before_row_validation(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        kb = str(root / "kb")
        docs = root / "docs"
        value = "Zq7" + "mtR4vKp2"
        heading = 'Setup "database"'
        commit(docs, {"guide.md": f"# {heading}\n\nConnection setup.\n"})
        code, output = run(init, "--kb", kb, "--pack", "code-repo")
        self.assertEqual(code, 0, output)
        code, output = run(add_source, "docs", str(docs), "--kind", "doc", "--kb", kb)
        self.assertEqual(code, 0, output)
        context = load_kb_context(kb, sources="skip")

        cases = (
            ("connection", "application_name=app password=synthetic-pw", 2),
            ("assignment", f"password={value}", 1),
            ("location", "ORDER_DB_PASSWORD is kept in vault at kv/order/live/db, owner order-team", 0),
        )
        for node_id, summary, expected in cases:
            with self.subTest(node=node_id):
                row = {"id": node_id, "type": "module", "label": "Setup", "summary": summary,
                       "attrs_json": {"path": "guide.md"}, "origin": "agent", "confidence": "heuristic"}
                code, output = run(record, "node", "--kb", kb, "--json", json.dumps(row),
                                   "--evidence", f"docs:guide.md:{heading}")
                self.assertFalse(any(v in output for v in (value, "synthetic-pw")),
                                 "the password appeared in CLI output")
                self.assertEqual(code, expected, output)
                with context.codec.look(str(context.dump_dir)) as unit:
                    stored = unit.get("node", (node_id,))
                    evidence = list(unit.find("evidence", row_key=f"node:{node_id}"))
                if expected:
                    self.assertIsNone(stored)
                    self.assertEqual(evidence, [])
                else:
                    self.assertEqual(stored and stored["summary"], summary)
                    self.assertEqual(len(evidence), 1)
                    self.assertIn(heading, json.loads(evidence[0]["locator_json"])["section"])


class RowsRefusedTest(unittest.TestCase):
    def setUp(self) -> None:
        self.maxDiff = None
        self.store = SqliteStore(str(Path(self.enterContext(tempfile.TemporaryDirectory())) / "kb.db"))
        self.checks = self.enterContext(closing(RowChecks(PACK)))

    def said_of(self, table: str, change: dict) -> list[str]:
        """What is wrong with the row when it comes in."""
        return [f.reason for f in self.checks.look({table: [GOOD[table][0] | change]})[1]]

    def told(self, rows: Rows) -> list[str]:
        with self.assertRaises(RowsRefused) as caught:
            self.store.rebuild(rows, PACK, "x")
        self.assertFalse(list(self.store.db_path.parent.iterdir()), "nothing stays behind")
        return caught.exception.faults

    def test_every_kind_of_row_takes_what_hangs_on_it(self) -> None:
        """Evidence, reviews and times; a search word and a concept link hang on their concept."""
        rows = rows_with("node")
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
        for table, change, sentence in OF_ONE_ROW + WITH_OTHERS:
            with self.subTest(table, **change):
                rows = rows_with(table, **change)
                self.assertEqual(self.told(rows), [sentence])
                self.assertEqual(faults_of(rows, PACK), [sentence])

    def test_what_comes_in_is_refused_in_the_same_words(self) -> None:
        for table, change, sentence in OF_ONE_ROW:
            with self.subTest(table, **change):
                front = f"{in_words(table, GOOD[table][0] | change)}: "  # SQLite tells all fields of a row in one sentence
                self.assertEqual(front + "; ".join(one.removeprefix(front).removesuffix(".") for one in self.said_of(table, change)) + ".", sentence)
        for table, change, _ in WITH_OTHERS:
            with self.subTest(table, **change):
                bad = any(re.search("[|\n]", str(value)) for column, value in change.items() if column != "row_key")
                self.assertEqual(self.said_of(table, change), [f"{in_words(table, GOOD[table][0] | change)}: {NO_NAME}"] if bad else [])
        for table, change, sentence in ONLY_COMING_IN:
            with self.subTest(table, **change):
                self.assertEqual([one[-len(sentence):] for one in self.said_of(table, change)], [sentence])

    def test_no_place_leads_out_of_the_folder_of_its_source(self) -> None:
        for table, name, path in ((t, n, p) for t in ("evidence", "chunk") for n in ("path", "doc_id", "file", "snapshot") for p in OUTSIDE):
            with self.subTest(table, name=name, path=path):
                change, said = {"locator_json": {name: path}}, f"locator {name} leaves the source folder"
                self.assertEqual([one.partition(": ")[2] for one in self.said_of(table, change)], [f"{said}."])
                done = apply_gateway_changes(rows_with(table), [Change("upsert", table, GOOD[table][0] | change)], PACK, faults_of)[1]
                self.assertEqual((done.ok, done.error), (False, said))

    def test_right_rows_are_taken_by_both(self) -> None:
        for table, change in TAKEN:
            with self.subTest(table, **{k: str(v)[:80] for k, v in change.items()}):
                row, rows = GOOD[table][0] | change, rows_with(table, **{k: v for k, v in change.items() if k == "type"})
                rows.upsert(table, row)
                self.assertEqual(faults_of(rows, PACK), [])
                self.assertEqual(self.checks.look({table: [row]}), ({table: [normalize_row(table, row)]}, []))

    def test_a_pack_without_relations_takes_none(self) -> None:
        self.assertEqual([f.column for f in RowChecks(replace(PACK, rels={})).look({"edge": GOOD["edge"]})[1]], ["rel"])

    def test_every_fault_of_every_row_that_comes_in_is_told_at_once(self) -> None:
        one, term = GOOD["node"][0], GOOD["term"][0]
        good, faults = self.checks.look({
            "node": [one, {**one, "id": "a|b", "origin": "guess", "attrs_json": {"path": 1, "other": 1}}, {**one, "label": None}],
            "term": [{**term, "term": "Word", "confidence": "sure"}], "concept": GOOD["concept"]})
        self.assertEqual([(f.table, f.key, f.column) for f in faults], [
            ("node", "a|b", "id"), ("node", "a|b", "attrs_json.path"), ("node", "a|b", "attrs_json.symbol"), ("node", "a|b", "attrs_json.other"),
            ("node", "a|b", "origin"), ("node", A, "label"), ("term", "Word|order", "term"), ("term", "Word|order", "confidence")])
        self.assertEqual(good, {"concept": GOOD["concept"]})

    def test_no_key_in_any_column_is_told(self) -> None:
        told, tried = self.checks.look({"node": [{**GOOD["node"][0], "origin": INVENTED, INVENTED: 1}]})[1], 0
        self.assertEqual([(f.column, f.reason[:44]) for f in told], [
            ("origin", f"Row {A}: '[masked]' is no origin"[:44]), ("[masked]", "table node has unknown column(s): ['[masked]"[:44])])
        for table, (right, *_) in GOOD.items():
            for column in right:
                for value in (INVENTED, INVENTED + "|", [INVENTED], {INVENTED: INVENTED}, f'{{"{INVENTED}": "{INVENTED}"', {"day": INVENTED, INVENTED: 1, "path": f"/{INVENTED}"}):
                    for more in ({}, {INVENTED: INVENTED}, {"confidence": INVENTED}):
                        faults = self.checks.look({table: [{**right, **more, column: value}]})[1]
                        tried += bool(faults)
                        with self.subTest(table=table, column=column, value=value, more=more):
                            self.assertNotIn(INVENTED.lower(), repr(faults).lower())
        self.assertGreater(tried, 500)

    def test_every_rule_of_the_tables_has_a_name_and_a_sentence(self) -> None:
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as conn:
            make(conn, PACK)
            text = "\n".join(sql for name, sql in conn.execute("SELECT tbl_name, sql FROM sqlite_schema WHERE sql IS NOT NULL") if name in {m._meta.table_name for m in STORED})
        named = set(re.findall(r'CONSTRAINT "(\w+)" CHECK', text)) | set(re.findall(r"RAISE\(ABORT, '(\w+)'\)", text))
        self.assertEqual({n for n in named if not n.endswith("_json")} - set(SAYS), set())
        self.assertEqual(re.findall(r'(?<!" )CHECK \((?!elsewhere)[^\n]*', text), [], "a CHECK without a name says nothing to a person")

    def test_a_number_and_a_written_review_stay(self) -> None:
        """Also for who opens the database with other means."""
        self.store.rebuild(rows_with("node"), PACK, "x")
        with closing(sqlite3.connect(self.store.db_path)) as conn:
            for statement, rule in (("UPDATE node SET uid = 9", "number_stays"), ("UPDATE review_row SET reason = 'other'", "review_stays"), ("DELETE FROM review_row", "review_stays")):
                with self.subTest(statement), self.assertRaisesRegex(sqlite3.IntegrityError, rule):
                    conn.execute(statement)

    def test_a_row_or_a_number_that_is_there_twice(self) -> None:
        found = refusal_of(rows_with("node"), PACK, {key_of(t, row): 7 if t == "node" else n for t, rows in GOOD.items() for n, row in enumerate(rows, 100 * len(t))})
        self.assertIn(f"Row {B}: its number belongs to another row too.", found.every if found else ())
        self.assertIn(f"Row {A}: this row is there twice.", of_sqlite("SQLITE_CONSTRAINT_UNIQUE", "UNIQUE constraint failed: node.id", "node", GOOD["node"][0]))
        self.assertIn(f"attrs_json {FORM}", of_sqlite("SQLITE_CONSTRAINT_CHECK", "CHECK constraint failed: attrs_json", "node", GOOD["node"][0]))

    def test_a_relation_joins_only_types_that_its_pack_lets_it_join(self) -> None:
        bare, module = {"type": "bare", "attrs_json": "{}"}, {"type": "module", "attrs_json": '{"path": "a.py"}'}
        for rel, start, end, told in (
            ("calls", bare, {}, f"Relation {A} -> calls -> {B}: a relation 'calls' cannot start at a 'bare'. "
             "Allowed: class, function, module, procedure, trigger."),
            ("calls", {}, module, f"Relation {A} -> calls -> {B}: a relation 'calls' cannot lead to a 'module'. "
             "Allowed: class, function, procedure."),
            ("paired", {}, {}, f"Relation {A} -> paired -> {B}: no pack joins a 'function' to a 'function' with 'paired'."),
            ("paired", {}, bare, ""),
        ):
            with self.subTest(rel, start=start, end=end):
                rows = rows_with("edge", rel=rel)
                rows.set_table("evidence", [])
                rows.set_table("node", [dict(n, **change) for n, change in zip(rows.table("node"), (start, end), strict=True)])
                self.assertEqual(self.told(rows) if told else faults_of(rows, PACK), [told] if told else [])

    def test_a_name_that_cannot_stand_in_a_row_key(self) -> None:
        for table, column, name, said in (("node", "id", "a|b", "Row a|b"), ("source", "name", "a\nb", "Source a\\nb"), ("chunk", "chunk_id", "a\rb", "Passage a\\rb"),
                                          ("term", "term", "a|b", "Search word a|b for order")):
            with self.subTest(table):
                rows = rows_with("node")
                rows.set_table(table, [*rows.table(table), {**rows.table(table)[0], column: name}])
                self.assertEqual(self.told(rows), [f"{said}: {NO_NAME}"])

    def test_a_former_name_is_no_joined_name_either(self) -> None:
        for name, said in (("a|b", "a|b"), ("a\nb", "a\\nb"), ("a\rb", "a\\rb")):
            rows = rows_with("node")
            rows.set_table("former_name", [{"name": "fn.old", "node": A}, {"name": name, "node": A}])
            self.assertEqual(self.told(rows), [f"Former name {said} of {A}: {NO_NAME}"])

    def test_a_fault_hides_no_other(self) -> None:
        """Neither one of another row, nor one of a row that refers to the faulty row; and what only follows is not told."""
        rows = rows_with("node", attrs_json='{"path": 1, "symbol": "one"}')
        rows.set_table("edge", [*rows.table("edge"), {"src": A, "rel": "paired", "dst": B, **DRAWN}, {"src": "a|b", "rel": "calls", "dst": B, **DRAWN}])
        rows.set_table("concept", [*rows.table("concept"), {"key": "c|d", "phrase": "", "confidence": "heuristic"}])
        rows.set_table("term", [dict(rows.table("term")[0], concept="c|d"), dict(rows.table("term")[0], term="other", concept="none")])
        rows.set_table("node_concept", [dict(rows.table("node_concept")[0], confidence="sure")])
        rows.set_table("evidence", [*rows.table("evidence"), dict(rows.table("evidence")[0], kind="minutes", seq=2)])
        self.assertEqual(sorted(self.told(rows)), sorted([
            f"Relation a|b -> calls -> {B}: the row 'a|b' {NOT_HERE}", f"Concept c|d: {NO_NAME}",
            f"Row {A}: field 'path' on 'function': expected text, got int.",
            f"Relation {A} -> paired -> {B}: no pack joins a 'function' to a 'function' with 'paired'.",
            f"Evidence 2 of node:{A}: evidence of the kind 'minutes' cannot support a 'function'.",
            f"Search word other for none: the concept 'none' {NOT_HERE}",
            f"Concept order on {A}: 'sure' is no confidence of this knowledge base. Allowed: {SURE}.",
        ]))

    def test_every_wrong_column_of_a_row_is_told_at_once(self) -> None:
        proof = {"row_key": "node:n", "seq": 1, "kind": "doc", "source": "s", "locator_json": "{}", "anchor_json": "{}"}
        bare = {k: v for k, v in proof.items() if k not in ("kind", "source")}
        for row, said in (
            ({**bare, "more": "x"}, "table evidence missing column kind, source; table evidence has unknown column(s): ['more']"),
            ({**bare, "seq": "1", "locator_json": "{"}, "table evidence missing column kind, source; table evidence.seq must be int, got str"),
            ({**proof, "b": 1, "a": 1}, "table evidence has unknown column(s): ['a', 'b']"),
            ({**proof, "seq": True}, "table evidence.seq must be int, got bool"),
        ):
            with self.subTest(said), self.assertRaises(ValueError) as told:
                normalize_row("evidence", row)
            self.assertEqual(str(told.exception), said)

    def test_what_no_column_can_hold_is_told(self) -> None:
        for table, change, said in (("node", {"summary": "\ud800"}, f"Row {A}"), ("review", {"round": 2**70}, f"Review {2**70} of node:{A}")):
            told = self.told(rows_with(table, **change))
            self.assertEqual(len(told), 1)
            for one in (told[0], *self.said_of(table, change)):
                self.assertTrue(one.startswith(f"{said}: {KIND} ("), one)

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
        rows.set_table("term", [dict(rows.table("term")[0], term=f"WORD{n}") for n in range(25)])
        told = self.told(rows)
        self.assertEqual((len(told), told[0], told[-1]), (21, f"Row {A}: attrs_json must be a JSON object.", "6 more"))


class OfOneChange(unittest.TestCase):
    """A command looks at the rows that it writes, with what they refer to, and says what is wrong before it writes."""

    def write(self, rows: Rows, table: str, row: dict) -> str:
        after, done = apply_gateway_changes(rows, [Change("upsert", table, row)], PACK, faults_of)
        self.assertEqual(after is rows, not done.ok)
        return done.error or ""

    def test_a_row_stands_with_all_that_it_refers_to(self) -> None:
        rows = rows_with("node")
        rows.set_table("evidence", [*rows.table("evidence"), dict(rows.table("evidence")[0], row_key=f"edge:{A}|calls|{B}")])
        rows.set_table("source", [*rows.table("source"), dict(rows.table("source")[0], name="other")])
        rows.set_table("node", [*rows.table("node"), dict(rows.table("node")[0], id="fn.apart")])
        some = with_parents(rows, [("edge", (A, "calls", B)), ("term", ("no such word", "order"))])
        self.assertEqual({t: n for t, n in some.counts().items() if n}, {"source": 1, "node": 2, "edge": 1, "evidence": 1})
        self.assertEqual((some.table("evidence")[0]["row_key"], some.table("source")[0]["name"]), (f"edge:{A}|calls|{B}", "app"))
        self.assertEqual(with_parents(rows, [("review", (f"node:{A}", 1))]).counts()["node"], 1)
        self.assertEqual(with_parents(rows, [("evidence", ("node:a|b", 1)), ("evidence", ("nothing", 1))]).counts(), Rows().counts())

    def test_an_old_fault_elsewhere_stops_no_repair(self) -> None:
        rows = rows_with("node", attrs_json='{"path": 1, "symbol": "one"}')  # both ends of the relation and its evidence are at fault
        rows.set_table("evidence", [dict(rows.table("evidence")[0], source="none")])
        rows.set_table("edge", [dict(rows.table("edge")[0], confidence="sure")])
        good = GOOD["node"][0]
        self.assertEqual(self.write(rows, "edge", GOOD["edge"][0]), "")
        self.assertEqual(self.write(rows, "node", good), "")
        self.assertEqual(self.write(rows, "term", dict(GOOD["term"][0], term="another")), "")

    def test_the_fault_of_the_written_row_is_told_once_though_it_is_old(self) -> None:
        wrong = {"attrs_json": '{"path": 1, "symbol": "one"}'}
        self.assertEqual(self.write(rows_with("node", **wrong), "node", {**GOOD["node"][0], **wrong, "summary": "new"}),
                         f"Row {A}: field 'path' on 'function': expected text, got int.")

    def test_nothing_new_is_tied_to_a_row_whose_type_is_unknown(self) -> None:
        rows = rows_with("node", type="nosuch")
        for name in ("edge", "evidence"):
            rows.set_table(name, [])
        self.assertIn("cannot start at a 'nosuch'", self.write(rows, "edge", GOOD["edge"][0]))
        self.assertIn("cannot support a 'nosuch'", self.write(rows, "evidence", GOOD["evidence"][0]))

    def test_what_a_change_makes_wrong_in_other_rows_is_told(self) -> None:
        rows = rows_with("node")
        rows.set_table("edge", [])
        self.assertEqual(self.write(rows, "node", dict(GOOD["node"][0], type="decision", attrs_json="{}")),
                         f"Evidence 1 of node:{A}: evidence of the kind 'code' cannot support a 'decision'.")

    def test_only_the_store_imports_pydantic(self) -> None:
        for layer, module in (("domain", "x.py"), ("ports", "x.py"), ("application", "x.py"), ("scripts", "x.py"), ("adapters", "fs.py")):
            for line in ("import pydantic", "from pydantic_core import PydanticCustomError"):
                with self.subTest(module=module, line=line):
                    self.assertTrue(check_module_imports(layer, module, line))
        self.assertEqual(check_module_imports("adapters", "store/x.py", "import pydantic"), [])

    def test_row_checks_query_sqlite_in_chunks(self) -> None:
        checker = RowChecks(PACK)
        try:
            for count in (5, 60):
                nodes = [
                    {**GOOD["node"][0], "id": f"fn.app/m{i}.py::f{i}", "label": f"f{i}"}
                    for i in range(count)
                ]
                queries: list[str] = []
                checker._conn.set_trace_callback(lambda sql: queries.append(sql) if sql.lstrip().upper().startswith(("SELECT", "WITH")) else None)
                good, faults = checker.look({"node": nodes})
                checker._conn.set_trace_callback(None)
                self.assertEqual(faults, [], faults)
                self.assertEqual(len(good["node"]), count)
                self.assertLessEqual(len(queries), 2, f"count={count} queries={len(queries)}: {queries}")
        finally:
            checker.close()


if __name__ == "__main__":
    unittest.main()
