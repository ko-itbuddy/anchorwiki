"""The checks by Pydantic accept and refuse what the program accepts and refuses today. All values are invented."""

from __future__ import annotations

import subprocess
import sys
import unittest
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.checks import Fault, RowChecks  # noqa: E402
from kagkit.adapters.store.sqlite_store import faults_of  # noqa: E402
from kagkit.application.gateway import apply_gateway_changes  # noqa: E402
from kagkit.domain.faults import in_words  # noqa: E402
from kagkit.domain.layer_rules import check_module_imports  # noqa: E402
from kagkit.domain.model import TABLE_ORDER, Change, Rows, normalize_row  # noqa: E402
from kagkit.domain.pack_schema import EvidenceKindSpec, FieldSpec, NodeTypeSpec, RelSpec  # noqa: E402
from tests.test_keys_stay_hidden import INVENTED  # noqa: E402

GONE = object()  # in place of a value: the row lacks this column
# A type with a field of every kind, some with names that a class of Python has for itself.
FIELDS = {"need": "text", "word": "text?", "count": "int?", "size": "float?", "on": "bool?", "day": "date?", "model_config": "int?", "_a.b'": "int?", "copy": "int"}
_CODE = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
PACK = replace(
    _CODE, node_types={**_CODE.node_types, "thing": NodeTypeSpec("thing", "x", {n: FieldSpec.parse(n, s) for n, s in FIELDS.items()}),
                       "bare": NodeTypeSpec("bare", "x")},
    rels={**_CODE.rels, "joins": RelSpec("joins", "x", ("thing",), ("thing",))},
    evidence_kinds={**_CODE.evidence_kinds, "doc": EvidenceKindSpec("doc", "doc"), "of_bare": EvidenceKindSpec("of_bare", "doc", ("bare",))})
ATTRS: dict[str, Any] = {"need": "x", "copy": 1}
GRADED = {"origin": "extract", "confidence": "heuristic"}
PLACE = {"source": "s", "locator_json": '{"doc_id": "a.md"}', "anchor_json": "{}"}
RIGHT: dict[str, dict[str, Any]] = {
    "source": {"name": "s", "kind": "doc", "location": "x", "main_branch": None, "settings_json": "{}"},
    "node": {"id": "n1", "type": "thing", "label": "x", "summary": "x", "attrs_json": ATTRS, **GRADED},
    "edge": {"src": "n1", "rel": "joins", "dst": "n2", **GRADED},
    "evidence": {"row_key": "node:n1", "seq": 1, "kind": "doc", **PLACE},
    "chunk": {"chunk_id": "c", **PLACE, "parent_id": None, "text": "x"},
    "chunk_node": {"chunk_id": "c", "node_id": "n1", **GRADED},
    "concept": {"key": "k1", "phrase": "x", "confidence": "heuristic"},
    "concept_rel": {"src": "k1", "rel": "isA", "dst": "k2", "evidence": "x", "confidence": "heuristic"},
    "term": {"term": "word", "concept": "k1", "evidence": "x", **GRADED},
    "node_concept": {"node_id": "n1", "concept": "k1", "evidence": "x", "confidence": "heuristic"},
    "review": {"row_key": "node:n1", "round": 1, "verdict": "pass", "row_sha256": "0" * 64, "reason": "x", "reviewer_checklist_version": "1", "reviewed_at": "x"},
    "schema_migration": {"version": "1", "pack": "x", "applied_at": "x", "sha256": "x"},
    "former_name": {"name": "old", "node": "n1"},
}
ROW = dict[str, Any]
Wrong = tuple[str, ROW, str]  # table, what differs from the right row, the column that is named


def attrs(**given: Any) -> ROW:
    return {"attrs_json": {**ATTRS, **given}}


_TOOL = {"confidence": "tool-checked", "origin": "agent"}
WRONG: list[Wrong] = [
    # names
    *((table, {column: f"a{sign}b"}, column) for table, column in (
        ("source", "name"), ("node", "id"), ("chunk", "chunk_id"), ("concept", "key"), ("term", "term"), ("schema_migration", "version"),
        ("edge", "src"), ("edge", "rel"), ("edge", "dst"), ("chunk_node", "chunk_id"), ("chunk_node", "node_id"), ("concept_rel", "src"),
        ("concept_rel", "dst"), ("term", "concept"), ("node_concept", "node_id"), ("node_concept", "concept"), ("former_name", "name"), ("former_name", "node"),
    ) for sign in "|\n\r"),
    ("concept", {"key": " \t\u3000"}, "key"), ("concept", {"key": ""}, "key"),
    ("edge", {"dst": "n1"}, "dst"),
    ("term", {"term": "Word"}, "term"), ("term", {"term": "ÄRGER"}, "term"), ("term", {"term": "가A"}, "term"),
    # grades and other vocabularies
    ("node", _TOOL, "confidence"), ("edge", _TOOL, "confidence"), ("chunk_node", _TOOL, "confidence"), ("term", _TOOL, "confidence"),
    *((table, {"confidence": "tool-checked"}, "confidence") for table in ("concept", "concept_rel", "node_concept")),
    *((table, {"confidence": word}, "confidence") for table in ("node", "concept") for word in ("sure", "", "Heuristic", "model")),
    ("node", {"origin": "guess"}, "origin"), ("node", {"type": "none"}, "type"), ("edge", {"rel": "none"}, "rel"), ("edge", {"rel": "isA"}, "rel"),
    ("concept_rel", {"rel": "joins"}, "rel"), ("evidence", {"kind": "none"}, "kind"), ("source", {"kind": "none"}, "kind"), ("review", {"verdict": "ok"}, "verdict"),
    # counts and hashes
    ("evidence", {"seq": 0}, "seq"), ("evidence", {"seq": -1}, "seq"), ("evidence", {"seq": "1"}, "seq"), ("evidence", {"seq": True}, "seq"),
    ("evidence", {"seq": 1.0}, "seq"), ("evidence", {"seq": 2 ** 63}, "seq"), ("review", {"round": 0}, "round"), ("review", {"round": None}, "round"),
    *(("review", {"row_sha256": text}, "row_sha256") for text in ("", "0" * 63, "Z" * 64, "A" * 64, "0" * 64 + "\0", "0" * 65)),
    # columns
    *((table, {column: GONE}, column) for table in RIGHT for column in RIGHT[table]),
    *((table, {column: None}, column) for table in RIGHT for column in RIGHT[table] if column not in ("main_branch", "parent_id", "text")),
    *((table, {"more": "x"}, "more") for table in RIGHT), ("node", {"uid": 5}, "uid"),
    ("node", {"label": b"x"}, "label"), ("node", {"label": "\ud800"}, "label"), ("node", {"id": "\ud800"}, "id"), ("node", {"label": ["x"]}, "label"), ("chunk", {"text": {}}, "text"),
    # JSON
    *((table, {column: text}, column) for table, column in (
        ("source", "settings_json"), ("node", "attrs_json"), ("evidence", "locator_json"), ("evidence", "anchor_json"), ("chunk", "locator_json"), ("chunk", "anchor_json"),
    ) for text in ("", "{", "{'a': 1}", '{"a": NaN}', '{"a": 1e999}', '{"a": "\\ud800"}', {"a": float("inf")})),
    *(("node", {"attrs_json": text}, "attrs_json") for text in ("[]", "null", "5", '"x"', [], 5)),
    *((table, {"locator_json": {name: path}}, f"locator_json.{name}") for table in ("evidence", "chunk") for name in ("path", "doc_id", "file", "snapshot")
      for path in ("/etc/x", "../x", "a/../../x", "a\\..\\x", "C:\\x", "..")),
    # the fields of a type
    ("node", {"attrs_json": "{}"}, "attrs_json.copy"), ("node", {"attrs_json": {"copy": 1}}, "attrs_json.need"),
    ("node", attrs(need=None), "attrs_json.need"), ("node", attrs(other=1), "attrs_json.other"), ("node", attrs(field_0=1), "attrs_json.field_0"),
    ("node", {"type": "bare"}, "attrs_json.copy"),
    *(("node", attrs(**{name: value}), f"attrs_json.{name}") for name, values in {
        "need": (1, True, [], {}), "count": ("1", 1.0, 1.5, True, []), "size": ("1", False, {}), "on": (0, 1, "true"),
        "day": ("2026-1-5", "20260105", "2026-01-05\n", "x2026-01-05", "2026-01-05T00:00:00Z", "２026-01-05", "2026-01-05\0", 20260105, ""), "model_config": ("1",), "_a.b'": ("1",),
    }.items() for value in values),
]
FINE: list[tuple[str, ROW]] = [
    *((table, {}) for table in RIGHT), ("source", {"main_branch": "main"}), ("source", {"settings_json": "null"}), ("source", {"settings_json": 5}), ("source", {"name": ""}),
    ("node", {"id": ""}), ("node", {"label": "a|b\nc\0"}), ("node", {**_TOOL, "origin": "extract"}), ("node", {"confidence": "confirmed"}), ("node", {"type": "bare", "attrs_json": "{}"}),
    ("node", {"attrs_json": '{"need": "x", "copy": 1, "copy": 2}'}), ("term", {"term": "ärger"}), ("term", {"term": "말"}), ("term", {"term": "ß"}), ("concept_rel", {"dst": "k1"}),
    ("evidence", {"seq": 2 ** 63 - 1}), ("evidence", {"locator_json": {"doc_id": 5, "other": [1]}}), ("evidence", {"locator_json": {"path": None}}), ("evidence", {"locator_json": {"path": ["../x"]}}), ("evidence", {"anchor_json": "[1]"}),
    ("chunk", {"locator_json": {"title": "../x"}}), ("review", {"reviewer_checklist_version": ""}),
    *(("node", attrs(**{name: value})) for name, values in {
        "word": (None, "", INVENTED), "count": (None, 0, -5, 10 ** 400), "size": (None, 1, 1.5, 10 ** 400), "on": (None, True, False), "day": (None, "2026-01-05", "2026-99-99"),
        "model_config": (1,), "_a.b'": (None, 1),
    }.items() for value in values),
]
# Refused by the checks alone. STRICT turns a number for a text into its digits; a text column is for texts.
STRICTER: list[Wrong] = [("node", {"label": 5}, "label"), ("node", {"label": 1.5}, "label"), ("node", {"label": True}, "label"), ("source", {"main_branch": 5}, "main_branch"),
    ("chunk", {"text": None}, "text")]  # the database holds a passage whose text is not here; a command brings the text
# A place that is no object: from a file the database takes it, a command ends with AttributeError.
NO_PLACE: list[Wrong] = [(table, {"locator_json": text}, "locator_json") for table in ("evidence", "chunk") for text in ("[]", "null", "5", '"x"')]
# Columns whose fault is told in other words: a build says how the table calls the column of a name, or that `attrs_json` must be an
# object; and of a name with a `|` it says that no such row is there, where the checks say that no row can be called so.
OTHER_WORDS = {
    "node": ("attrs_json",), "edge": ("src", "dst"), "evidence": ("row_key",), "chunk_node": ("chunk_id", "node_id"), "concept_rel": ("src", "dst"),
    "term": ("concept",), "node_concept": ("node_id", "concept"), "review": ("row_key",), "former_name": ("node",)}
# What a row alone cannot tell; the database refuses it.
ONLY_WITH_OTHERS: list[tuple[str, ROW]] = [
    ("edge", {"dst": "none"}), ("chunk_node", {"node_id": "none"}), ("term", {"concept": "none"}), ("evidence", {"source": "none"}), ("chunk", {"parent_id": "none"}),
    ("evidence", {"row_key": "source:s"}), ("review", {"row_key": "source:s"}), ("review", {"row_key": "none"}), ("evidence", {"kind": "of_bare"}), ("edge", {"rel": "joins", "dst": "b"}),
]


def changed(table: str, change: ROW) -> ROW:
    return {k: v for k, v in {**RIGHT[table], **change}.items() if v is not GONE}


def base() -> Rows:
    rows = Rows({t: [normalize_row(t, RIGHT[t])] for t in ("source", "node", "concept", "chunk")})
    rows.upsert("node", {**RIGHT["node"], "id": "n2"})
    rows.upsert("node", {**RIGHT["node"], "id": "b", "type": "bare", "attrs_json": "{}"})
    rows.upsert("concept", {**RIGHT["concept"], "key": "k2"})
    return rows


def by_build(table: str, row: ROW) -> list[str]:
    rows = base()
    rows.upsert(table, row)
    return faults_of(rows, PACK)


def by_command(table: str, row: ROW) -> list[str]:
    return [error for error in [apply_gateway_changes(base(), [Change("upsert", table, row)], PACK, faults_of, allow_confirmed=True, by_tool=True)[1].error] if error]


def said_by(way: Callable[[str, ROW], list[str]], table: str, row: ROW) -> list[str] | str:
    """What is wrong with the row, nothing when it is taken, or the exception that ends the program: some wrong rows are met by no rule."""
    try:
        return way(table, row)
    except Exception as exc:  # noqa: BLE001
        return type(exc).__name__


def today(table: str, row: ROW) -> tuple[list[str] | str, list[str] | str]:
    return said_by(by_command, table, row), said_by(by_build, table, row)


class TestVerdicts(unittest.TestCase):
    def setUp(self) -> None:
        self.checks = RowChecks(PACK)

    def look(self, table: str, change: ROW) -> list[Fault]:
        return self.checks.look({table: [changed(table, change)]})[1]

    def test_every_row_of_the_examples_is_taken_as_it_is(self) -> None:
        for kb, pack in (("shop", "code-repo"), ("town-library", "policy-docs")):
            with self.subTest(kb):
                rows = SqlDumpCodec().read(str(ROOT / "examples" / kb / "kb" / "dumps"))
                tables = {t: rows.table(t) for t in TABLE_ORDER}
                self.assertGreater(sum(map(len, tables.values())), 150)
                used = TomlPackLoader().load(str(ROOT / "packs" / pack))
                self.assertEqual(faults_of(rows, used), [])
                self.assertEqual(RowChecks(used).look(tables), (tables, []))

    def test_wrong_rows_are_refused_by_both_in_the_same_words(self) -> None:
        same = 0
        for table, change, column in WRONG:
            with self.subTest(table=table, change=change):
                row, faults = changed(table, change), self.look(table, change)
                self.assertIn(column, [f.column for f in faults])
                build = said_by(by_build, table, row)
                self.assertTrue(build or said_by(by_command, table, row))
                if isinstance(build, str) or not build or column in OTHER_WORDS.get(table, ()) or change == {"label": b"x"}:
                    continue
                front = f"{in_words(table, row)}: "
                if "." in column:  # a build joins what is wrong with the fields of a type into one sentence
                    build = [f"{front}{one}." for one in build[0].removeprefix(front).removesuffix(".").split("; ")]
                self.assertLessEqual(set(build), {f.reason for f in faults})
                same += 1
        self.assertGreater(len(WRONG), 60)
        self.assertGreater(same, 60)

    def test_right_rows_are_taken_by_both(self) -> None:
        for table, change in FINE:
            with self.subTest(table=table, change=change):
                row = changed(table, change)
                self.assertEqual(today(table, row), ([], []))
                self.assertEqual(self.checks.look({table: [row]}), ({table: [normalize_row(table, row)]}, []))

    def test_where_the_checks_are_stricter(self) -> None:
        for table, change, column in STRICTER:
            with self.subTest(table=table, change=change):
                self.assertEqual(today(table, changed(table, change)), ([], []))
                self.assertEqual([f.column for f in self.look(table, change)], [column])
        for table, change, column in NO_PLACE:
            with self.subTest(table=table, change=change):
                self.assertEqual(today(table, changed(table, change)), ("AttributeError", []))
                self.assertEqual([f.column for f in self.look(table, change)], [column])

    def test_what_other_rows_tell_is_left_to_the_database(self) -> None:
        for table, change in ONLY_WITH_OTHERS:
            with self.subTest(table=table, change=change):
                self.assertTrue(all(isinstance(said, list) and said for said in today(table, changed(table, change))))
                self.assertEqual(self.look(table, change), [])

    def test_a_pack_without_relations_takes_none(self) -> None:
        self.assertEqual([f.column for f in RowChecks(replace(PACK, rels={})).look({"edge": [RIGHT["edge"]]})[1]], ["rel"])

    def test_every_fault_of_every_row_is_told_at_once(self) -> None:
        node, term = RIGHT["node"], RIGHT["term"]
        good, faults = self.checks.look({
            "node": [node, {**node, "id": "a|b", "origin": "guess", "attrs_json": {"copy": "1", "other": 1}}, {**node, "label": None}],
            "term": [{**term, "term": "Word", "confidence": "sure"}], "concept": [RIGHT["concept"]]})
        self.assertEqual([(f.table, f.key, f.column) for f in faults], [
            ("node", "a|b", "id"), ("node", "a|b", "attrs_json.copy"), ("node", "a|b", "attrs_json.need"), ("node", "a|b", "attrs_json.other"),
            ("node", "a|b", "origin"), ("node", "n1", "label"), ("term", "Word|k1", "term"), ("term", "Word|k1", "confidence")])
        self.assertEqual(good, {"concept": [RIGHT["concept"]]})


class TestNoKeyIsTold(unittest.TestCase):
    def test_a_key_in_any_column_appears_nowhere(self) -> None:
        checks, tried = RowChecks(PACK), 0
        told = checks.look({"node": [{**RIGHT["node"], "origin": INVENTED, INVENTED: 1}]})[1]
        self.assertEqual([(f.column, f.reason[:40]) for f in told], [
            ("origin", "Row n1: '[masked]' is no origin of this "), ("[masked]", "table node has unknown column(s): ['[mas")])
        for table, right in RIGHT.items():
            for column in right:
                for value in (INVENTED, INVENTED + "|", [INVENTED], {INVENTED: INVENTED}, f'{{"{INVENTED}": "{INVENTED}"', {"day": INVENTED, INVENTED: 1, "path": f"/{INVENTED}"}):
                    for more in ({}, {INVENTED: INVENTED}, {"confidence": INVENTED}):
                        faults = checks.look({table: [{**right, **more, column: value}]})[1]
                        tried += bool(faults)
                        with self.subTest(table=table, column=column, value=value, more=more):
                            self.assertNotIn(INVENTED.lower(), repr(faults).lower())
        self.assertGreater(tried, 500)


class TestWhereThePydanticIs(unittest.TestCase):
    def test_only_the_store_imports_it(self) -> None:
        for layer, module in (("domain", "x.py"), ("ports", "x.py"), ("application", "x.py"), ("scripts", "x.py"), ("adapters", "fs.py")):
            for line in ("import pydantic", "from pydantic_core import PydanticCustomError"):
                with self.subTest(module=module, line=line):
                    self.assertTrue(check_module_imports(layer, module, line))
        self.assertEqual(check_module_imports("adapters", "store/x.py", "import pydantic"), [])

    def test_a_question_does_not_load_it(self) -> None:
        code = "import sys, scripts.answer; print([m for m in ('scripts.answer', 'pydantic', 'pydantic_core') if m in sys.modules])"
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "['scripts.answer']"), done.stderr)


if __name__ == "__main__":
    unittest.main()
