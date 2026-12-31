"""A list as JSON, for another program: the rows with their field values, how many there are, and the word for the
next page. It is the object of `answer.py --format json`, so evidence and masks are those of every answer."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
import test_search_filters as shared  # noqa: E402
from gungye_wiki.domain.answer_schema import CitedFact, with_fields  # noqa: E402
from gungye_wiki.domain.redaction import MASK  # noqa: E402
from scripts import answer, query  # noqa: E402

KEY = "sk" + "-" + "a1b2" * 6  # invented


class FieldsTest(unittest.TestCase):
    def test_a_row_gets_its_field_values_masked_and_a_passage_none(self) -> None:
        facts = [CitedFact("a", "option", "a", "", "heuristic"), CitedFact("b", "chunk", "b", "", "heuristic")]
        attrs = {"size": 3, "password": "hunter2hunter2", "note": f"use {KEY}", "teams": ["x"]}
        rows = {"s1": {"kind": "nodes", "items": [{"id": "a", "attrs_json": json.dumps(attrs)}]}}
        row, passage = (fact.to_dict() for fact in with_fields(facts, rows))
        self.assertEqual((row["fields"]["size"], row["fields"]["teams"], row["fields"]["password"]), (3, ["x"], MASK))
        self.assertNotIn(KEY, row["fields"]["note"])
        self.assertNotIn("fields", passage)


class ListJsonTest(shared.FilterCommandsTest):
    test_both_commands_filter_and_say_so = test_both_commands_refuse_a_mistake_with_2 = None  # they run in their own file

    def listed(self, command, *args: str) -> dict:
        code, out, err = self.run_command(command, *args)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def test_every_page_gives_the_field_values_the_count_and_the_next_word(self) -> None:
        first = self.listed(query, "--type", "article", "--limit", "1", "--json")
        page = first["filter"][0]
        self.assertGreater(page["matched"], 1)
        self.assertIn("number", first["facts"][0]["fields"])
        second = self.listed(query, "--type", "article", "--limit", "1", "--after", page["next"], "--json")
        self.assertEqual(second["filter"][0]["matched"], page["matched"])
        self.assertNotEqual(second["facts"][0]["id"], first["facts"][0]["id"])
        same = self.listed(answer, "--type", "article", "--limit", "1", "--format", "json")
        self.assertEqual((set(same), same["facts"]), (set(first), first["facts"]))

    def test_the_answer_to_a_question_carries_no_field_values(self) -> None:
        said = self.listed(query, "이용규칙", "--json")
        self.assertTrue(said["facts"])
        self.assertFalse([fact for fact in said["facts"] if "fields" in fact])

    def test_the_lists_of_places_of_a_subject_are_text_only(self) -> None:
        for option in ("--quick", "--global"):
            code, out, err = self.run_command(query, "이용규칙", option, "--json")
            self.assertEqual((code, out), (2, ""))
            self.assertIn("--json", err)


if __name__ == "__main__":
    unittest.main()
