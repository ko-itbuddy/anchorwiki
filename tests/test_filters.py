"""A condition on a declared field is read by its kind, and every mistake says what would be right."""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.domain.filters import Condition, FilterError, declared, parse_condition  # noqa: E402

CODE = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
RULES = TomlPackLoader().load(str(ROOT / "packs" / "policy-docs"))
POLICY_FIELDS = (
    "effective_from, endpoint_env, environment, kind, measured_on, method, number, occurred_on, "
    "owner_team, precision, proposed_on, reason, runbook, severity, status, unit, value"
)


class ParseConditionTest(unittest.TestCase):
    def refused(self, text: str, pack=CODE, types=()) -> str:
        with self.assertRaises(FilterError) as caught:
            parse_condition(text, pack, types)
        return str(caught.exception)

    def test_the_value_gets_the_kind_that_the_pack_declares(self) -> None:
        for text, wanted in {
            "waits > 9": Condition("waits", ">", (9,)),
            "nullable=TRUE": Condition("nullable", "=", (True,)),
            "decided_on >= 2026-12-01": Condition("decided_on", ">=", ("2026-12-01",)),
            "owner == a team = b": Condition("owner", "=", ("a team = b",)),
            "owner ~ 운영": Condition("owner", "~", ("운영",)),
            "state in open, valid": Condition("state", "in", ("open", "valid")),
            "language!=java": Condition("language", "!=", ("java",)),
        }.items():
            with self.subTest(text):
                self.assertEqual(replace(parse_condition(text, CODE), types=()), wanted)

    def test_a_wrong_field_or_type_names_what_there_is(self) -> None:
        self.assertEqual(f"unknown field 'since'; there are: {POLICY_FIELDS}", self.refused("since > 1", RULES))
        said = self.refused("effective_from > 2026-01-01", RULES, ("article",))
        self.assertTrue(said.endswith("there are: number"), said)
        self.assertEqual(
            "unknown type 'rule'; there are: article, idea, incident, infra_resource, measurement, obligation, penalty, regulation",
            self.refused("number = 1", RULES, ("rule",)),
        )
        self.assertNotIn("ext.item", self.refused("number = 1", RULES, ("ext.item",)).partition(";")[2])  # in no search

    def test_a_wrong_value_says_what_the_field_is(self) -> None:
        for text in ("decided_on >= soon", "decided_on = 2026-02-30", "decided_on in 2026-01-01,x"):
            self.assertIn("decided_on is a date, such as", self.refused(text))
        self.assertIn("waits is a whole number", self.refused("waits = 1.5"))
        self.assertIn("nullable is true or false", self.refused("nullable = yes"))
        self.assertIn("has no order", self.refused("nullable > false"))
        self.assertIn("~ looks inside a text", self.refused("decided_on ~ 2026"))

    def test_what_cannot_be_read_shows_the_form(self) -> None:
        for text in ("", "owner", "owner =", "= x", "owner in", "owner like x"):
            with self.subTest(text):
                self.assertIn("FIELD OP VALUE", self.refused(text))
        self.assertIn("one or more values", self.refused("owner in ,"))

    def test_a_field_of_two_kinds_asks_for_the_type(self) -> None:
        from gungye_wiki.domain.pack_schema import FieldSpec

        types = dict(RULES.node_types)
        types["penalty"] = replace(types["penalty"], fields={"number": FieldSpec("number", "int")})
        pack = replace(RULES, node_types=types)
        self.assertEqual(declared(pack)["number"], {"int": ["penalty"], "text": ["article"]})
        self.assertIn("int in penalty; text in article", self.refused("number = 3", pack))
        self.assertEqual(parse_condition("number = 3", pack, ("penalty",)).values, (3,))

    def test_a_row_without_a_value_is_neither_a_yes_nor_a_no(self) -> None:
        for text in ("waits > 1", "waits != 1", "waits in 1,2"):
            self.assertIsNone(parse_condition(text, CODE).holds(None))
        self.assertIs(parse_condition("waits in 1,2", CODE).holds(2), True)
        self.assertIs(parse_condition("waits != 1", CODE).holds(1), False)
        self.assertIs(parse_condition("waits > 9", CODE).holds(10), True)
        self.assertIs(parse_condition("owner ~ TEAM", CODE).holds("the team"), True)


if __name__ == "__main__":
    unittest.main()
