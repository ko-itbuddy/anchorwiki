"""A two-way relation is drawn ↔ wherever a relation is shown, a one-way one keeps its direction."""

from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.application.query_text import ResultText
from gungye_wiki.application.query_uc import _say_what_is_known
from gungye_wiki.domain.answer_schema import _Page, grade_badge
from gungye_wiki.domain.relations import IN, grouped, lines_of_relations

PACKS = Path(__file__).resolve().parents[1] / "packs"
TWO = {"src": "a", "rel": "relates_to", "dst": "b", "two_way": True, "confidence": "confirmed"}
ONE = {"src": "a", "rel": "blocks", "dst": "b", "confidence": "confirmed"}


class Arrows(unittest.TestCase):
    def test_the_meaning_of_a_relation_decides(self) -> None:
        pack = TomlPackLoader().load(str(PACKS / "jira-tickets"))
        self.assertTrue(pack.two_way("relates_to", "ticket", "ticket"))
        self.assertTrue(pack.two_way("same_subject", "decision", "decision"))
        self.assertFalse(pack.two_way("blocks", "ticket", "ticket"))
        self.assertFalse(pack.two_way("unheard_of", "ticket", "ticket"))

    def test_a_query_marks_the_two_way_relations_it_found(self) -> None:
        pack = TomlPackLoader().load(str(PACKS / "jira-tickets"))
        raw_nodes = {"a": {"type": "ticket"}, "b": {"type": "ticket"}}
        nodes = SimpleNamespace(read=lambda ids: {i: raw_nodes[i] for i in ids if i in raw_nodes}, get=raw_nodes.get)
        wiki = SimpleNamespace(pack=pack, nodes=nodes, decisions={}, open_among=lambda ids: [])
        so_far = SimpleNamespace(weak=set(), linked_by={}, results={"e": {"kind": "edges", "items": [dict(TWO, two_way=False), dict(ONE)]}})
        _say_what_is_known(wiki, so_far, SimpleNamespace())
        self.assertEqual([e.get("two_way", False) for e in so_far.results["e"]["items"]], [True, False])

    def test_a_link_without_a_reason_is_no_confirmed_ground(self) -> None:
        link = {**TWO, "no_reason": True, "confirmed_by": "person"}
        page = SimpleNamespace(badge=grade_badge, now=False, dated=lambda when: "")
        self.assertIn("`[heuristic:미확인]` `a` ↔ `relates_to` ↔ `b` [무슨 관계인지 정해지지 않음]", _Page.edge_line(page, link))
        self.assertIn("b [heuristic:미확인] [what relation it is was never said]", ResultText(SimpleNamespace(decisions={}), {}, False, {})._edges([link])[0])
        self.assertEqual(grade_badge({**TWO, "confirmed_by": "person"}), "[confirmed:person]")

    def test_a_line_of_the_answer(self) -> None:
        page = SimpleNamespace(badge=lambda e: "b", now=False, dated=lambda when: "")
        self.assertIn("`a` ↔ `relates_to` ↔ `b`", _Page.edge_line(page, TWO))
        self.assertIn("`a` --`blocks`--> `b`", _Page.edge_line(page, ONE))

    def test_a_line_of_a_query(self) -> None:
        wiki = SimpleNamespace(decisions={})
        two, one = ResultText(wiki, {}, False, {})._edges([TWO, ONE])
        self.assertIn("a ↔ relates_to ↔ b", two)
        self.assertIn("a --blocks--> b", one)

    def test_a_link_that_a_service_says(self) -> None:
        def entry(rel: str) -> dict:
            return {"rel": rel, "direction": IN, "why": "", "item": {
                "id": "other", "label": "Other", "type": "view", "place": "", "confidence": "confirmed", "link": {"by": []}}}

        def written(rel: str, names: dict) -> str:
            one = {"id": "me", "label": "Me", "type": "view", "place": "", "confidence": "confirmed",
                   "groups": grouped([entry(rel)], {}, {rel: rel}, names)}
            return "\n".join(lines_of_relations([one], lambda row: "b", korean=False))

        self.assertIn("Other ↔ Me", written("twin_of", {("twin_of", IN): ("같은 것", "twin of", True)}))
        self.assertIn("Other → Me", written("relates_to", {}))


if __name__ == "__main__":
    unittest.main()
