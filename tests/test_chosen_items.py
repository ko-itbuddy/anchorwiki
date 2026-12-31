"""The file that a person reads and corrects: what is written into it is read out of it, and nothing in it is out of sight."""

from __future__ import annotations

import unittest

import tests  # noqa: F401 - settings of its own
import gungye_wiki.adapters  # noqa: F401  the reader of Markdown
from gungye_wiki.domain.chosen_items import IGNORABLE, TITLES, Chosen, Item, Relation, numbered_anew, read, section_of, visible, written
from gungye_wiki.domain.chunking import chunk_markdown_sections

HARD = "first\n\n# no heading\n## policy_rule.9\n- label: no line\n> quote\n  > ```\n---\n<!-- seen"
CHOSEN = Chosen("ko", ("policy-docs", "work-log"), (
    Item("policy_rule.1", "policy_rule", "a: b", HARD), Item("policy_rule.2", "policy_rule", "둘째", "", {"owner": "가게\n점장"}),
    Item("decision.1", "decision", "```", "===", {"state": "open"})), (Relation("policy_rule.1", "same_subject", "decision.1"),))


class ChosenItemsTest(unittest.TestCase):
    def test_what_is_written_is_read(self) -> None:
        self.assertEqual(read(written(CHOSEN)), CHOSEN)
        self.assertEqual(read("\ufeff" + written(CHOSEN).replace("\n", "\r\n")), CHOSEN)

    def test_each_section_is_one_passage_that_holds_the_whole_item(self) -> None:
        passages = chunk_markdown_sections("s", "d", written(CHOSEN))
        places = [(c.locator["section"], c.locator["paragraph"]) for c in passages]
        headings = [*(item.id for item in CHOSEN.items), "relation.1"]
        self.assertEqual(places, [(TITLES["ko"], 1), *((section_of(CHOSEN, one), 1) for one in headings)])
        self.assertIn("<!-- seen", passages[1].text)

    def test_a_sign_without_a_shape_does_not_go(self) -> None:
        table = [chr(n) for first, last in IGNORABLE for n in range(first, last + 1)]
        self.assertEqual(len(table), 4174)
        others = ["\x07", "\u200e", "\ue000", "\ud800", "\u0378", "\U000e0200", "\uffff", "\u2800", "\ufffc"]  # Cc, Cf, Co, Cs and Cn, and two more
        self.assertEqual({visible(f"a{sign}b") for sign in [*table, *others]}, {"ab"})
        for text in ("\ud55c\uae00", "\u1112\u1161\u11ab", "\u0e17\u0e35\u0e48", "\u0939\u093f\u0928\u094d\u0926\u0940", "e\u0301 \xe9", "a\tb\nc", "\u4f8b, 100 \u20a9"):
            self.assertEqual(visible(text), text)
        self.assertEqual(visible("a\xa0b\u3000c\u2009d"), "a b c d")

    def test_what_nobody_sees_does_not_go(self) -> None:
        self.assertEqual(visible("  a\u200bb\u202e \u3164\U000e0041\ufe01c  \r\nd\u2028e\x07 "), "ab c\nd\ne")
        hidden = written(CHOSEN).replace("a: b", "a: b\u200b\u2060")
        self.assertEqual(read(hidden), CHOSEN)

    def test_numbers_do_not_tell_what_was_taken_out(self) -> None:
        left = Chosen("ko", ("policy-docs",), (CHOSEN.items[1], CHOSEN.items[2]), CHOSEN.relations)
        anew, cut = numbered_anew(left)
        self.assertEqual(([item.id for item in anew.items], anew.relations, cut), (["policy_rule.1", "decision.1"], (), 1))

    def test_a_line_that_cannot_be_read_is_named(self) -> None:
        text = written(CHOSEN)
        for wrong, said in (
            (text.replace("- pack:", "my note\n- pack:"), "line 3"), (text.replace(TITLES["ko"], "Mine"), "line 1"),
            (text.replace("- label: 둘째\n", ""), "'policy_rule.2' has no line '- label:'"), (text.replace("- label: 둘째", "- label:"), "no label"),
            (text.replace("## policy_rule.2", "## policy_rule.1"), "more than one item"), (text.replace("## decision.1", "## rule.1"), "do not go together"),
            (text.replace("- to: decision.1", ""), "from, relation and to"), (text.replace("- state: open", "- state: open\n- state: open"), "stands twice"),
            (text.split("## ")[0], "no item"), (text.replace("- pack: policy-docs, work-log", "- pack:"), "no pack"),
        ):
            with self.subTest(said), self.assertRaisesRegex(ValueError, said):
                read(wrong)


if __name__ == "__main__":
    unittest.main()
