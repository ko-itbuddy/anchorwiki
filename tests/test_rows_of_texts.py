"""What laws and unit files become, decided without files, a knowledge base or a clock."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.domain.design_unit import DesignUnitSpec  # noqa: E402
from gungye_wiki.domain.law_text import amended_act, file_slug  # noqa: E402
from gungye_wiki.domain.pack_schema import FieldSpec, RelSpec  # noqa: E402
from gungye_wiki.domain.unit_rows import fields_of_unit, keyword_key, relation_below, type_of_unit  # noqa: E402


class LawTextTest(unittest.TestCase):
    def test_the_act_that_is_amended(self) -> None:
        for text, act in (
            ("# B\namends: 규칙 하나\n\n본문", "규칙 하나"),
            ("amends = A b \r\nmore", "A b"),
            ("it amends nothing\namends:  C", "C"),
            ("amendsamends: D", "D"),
            ("amends:   ", ""),
            ("no such word", ""),
        ):
            with self.subTest(text):
                self.assertEqual(amended_act(text), act)
                found = re.search(r"amends\s*[:=]\s*(.+)", text)
                self.assertEqual(found.group(1).strip() if found else "", act)

    def test_the_slug_of_a_file(self) -> None:
        self.assertEqual(file_slug("b/둘째 개정 (2025).md"), "b_둘째_개정_2025")
        self.assertEqual(file_slug("_a__b.v2.txt"), "a__b_v2")


class UnitRowsTest(unittest.TestCase):
    def test_the_type_is_its_own_kind_or_the_first_that_the_pack_has(self) -> None:
        self.assertEqual(type_of_unit("ticket", {"screen", "ticket"}), "ticket")
        self.assertEqual(type_of_unit("component", {"page", "ticket"}), "page")
        self.assertEqual(type_of_unit("component", {"component"}), "component")
        self.assertIsNone(type_of_unit("screen", {"component", "function"}))

    def test_a_required_field_is_never_left_out(self) -> None:
        fields = {
            "unit_id": FieldSpec("x", "text"), "file_key": FieldSpec("x", "text"), "width": FieldSpec("x", "int"), "owner": FieldSpec("x", "text"),
            "height": FieldSpec("x", "int", required=False), "team": FieldSpec("x", "text", required=False)}
        self.assertEqual(
            fields_of_unit(DesignUnitSpec("u1", "Home"), fields),
            {"unit_id": "u1", "file_key": "", "width": 0, "owner": "", "height": None})

    def test_a_keyword_without_a_letter_has_a_key_too(self) -> None:
        self.assertEqual(keyword_key("Sign In"), keyword_key("sign-in"))
        self.assertRegex(keyword_key("!!!"), r"^kw\.[0-9a-f]{12}$")

    def test_the_relation_to_the_parent_is_one_that_the_pack_allows(self) -> None:
        contains = RelSpec("contains", "", src=("page",), dst=("page",))
        uses = RelSpec("uses_component", "", src=("screen",), dst=("component",))
        rels = {"contains": contains, "uses_component": uses}
        self.assertEqual(relation_below("page", "page", rels), "contains")
        self.assertEqual(relation_below("screen", "component", rels), "uses_component")
        self.assertIsNone(relation_below("screen", "screen", rels))
        self.assertIsNone(relation_below("page", "page", {}))


if __name__ == "__main__":
    unittest.main()
