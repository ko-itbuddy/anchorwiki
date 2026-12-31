"""A name with types holds dots and brackets; every place that cuts a name leaves them whole."""

import ast
import unittest
from pathlib import Path

import tests
from gungye_wiki.domain.code_map import CodePlace
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.names import is_called, keys_of_name, keys_of_row
from gungye_wiki.domain.node_id import new_id, search_text
from gungye_wiki.domain.proof import Lines, called_as, calls_constructor, missing_receiver
from gungye_wiki.domain.renamed import _shorter
from gungye_wiki.domain.writer_rules import gap_of_call

PATH = "app/(shop)/P.java"
ID = new_id("function", "s", PATH, "P.of(java.sql.Date)")
CUTS = {"split", "rsplit", "partition", "rpartition"}


class TypedNames(unittest.TestCase):
    def test_the_id_holds_the_name_as_it_is_written(self) -> None:
        self.assertEqual(ID, "fn.s/app/(shop)/P.java::P.of(java.sql.Date)")

    def test_search_text_leaves_the_types_out(self) -> None:
        self.assertEqual(search_text(ID), "P P.of")

    def test_a_row_is_found_with_and_without_types_and_by_its_last_name(self) -> None:
        keys = keys_of_row(ID, "P.of(java.sql.Date)")
        self.assertIn("of", keys)
        self.assertFalse(keys & {"date)", "sql"})
        for typed in (ID, "P.of(java.sql.Date)", "of(java.sql.Date)", "P.of", "of"):
            name = typed.lower()
            self.assertTrue(keys_of_name(name) & keys, name)
            self.assertTrue(is_called(ID, "P.of(java.sql.Date)", name), name)
        self.assertFalse(is_called(ID, "P.of(java.sql.Date)", "p.of(int)"))

    def test_a_bracket_in_a_path_is_no_list_of_types(self) -> None:
        row = new_id("module", "s", "app/(shop)")
        self.assertIn("(shop)", keys_of_row(row, "(shop)"))
        self.assertTrue(is_called(row, "shop", "app/(shop)"))

    def test_a_gap_is_answered_by_the_name_that_is_called(self) -> None:
        gap = {"id": "gap.1", "type": "gap", "label": "of", "summary": "", "origin": "extract", "confidence": "heuristic",
               "attrs_json": '{"from": "fn.s/a.java::A.run", "rel": "calls", "raw": "of", "state": "open"}'}
        evidence = {"kind": "code", "source": "s", "locator_json": '{"path": "a.java", "line": 3}', "anchor_json": '{"sha256": "x"}'}
        rows = Rows({"node": [gap], "evidence": [{**evidence, "row_key": "node:gap.1", "seq": 1}]})
        relation = {"src": "fn.s/a.java::A.run", "rel": "calls", "dst": ID}
        self.assertEqual(gap_of_call(rows, relation, [evidence]), "gap.1")

    def test_proof_reads_the_class_and_the_called_name(self) -> None:
        self.assertEqual(called_as(ID), ["of"])
        self.assertTrue(calls_constructor("fn.s/P.java::P.P(java.sql.Date)", "new self(day)"))
        said = missing_receiver(
            "of", "thing.of(day)", Lines("s", "A.java", 1, 1), Lines("s", "app/(shop)/Other.java", 2, 2), "P.of(java.sql.Date)", [])
        self.assertIn("'P'", said)
        self.assertNotIn("'sql'", said)

    def test_the_name_without_its_class_keeps_its_types(self) -> None:
        place = CodePlace("s", PATH, "P.of(java.sql.Date)", 1, 2)
        self.assertIn(new_id("function", "s", PATH, "of(java.sql.Date)"), _shorter(place, {}))
        self.assertNotIn(new_id("function", "s", PATH, "Date)"), _shorter(place, {}))


class OnePlaceCutsNames(unittest.TestCase):
    def test_no_other_module_cuts_a_qualname_at_a_dot(self) -> None:
        found = []
        for file in sorted((Path(__file__).resolve().parent.parent / "gungye_wiki").rglob("*.py")):
            if file.name == "qualified_name.py":
                continue
            for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in CUTS):
                    continue
                value = node.func.value
                called = getattr(value, "id", getattr(value, "attr", ""))
                if called == "qualname" and node.args and getattr(node.args[0], "value", None) == ".":
                    found.append(f"{file.name}:{node.lineno}")
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
