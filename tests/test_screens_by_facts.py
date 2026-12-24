"""A stored screen and its code are joined when stored facts of both agree. All designs and code are invented."""

from __future__ import annotations

import unittest

from kagkit.domain.model import TOOL_CHECKED
from kagkit.domain.row_hash import compute_row_sha256
from kagkit.domain.screen_facts import screen_facts
from tests.invented_screens import Invented
from tests.test_route_map import NEEDS_PARSERS
from tests.wiki_of_a_screen import InTheWiki


class Joining(unittest.TestCase):
    def one(self, *texts: str, label: str = "화면") -> Invented:
        shop = Invented()
        shop.code("Refund.tsx", "환불 신청", buttons=(("환불하기", "/api/refunds"),))
        shop.screen("refund", label, *texts, drawn_by="Refund.tsx")
        return shop

    def test_what_is_enough(self) -> None:
        for texts, label, joined in (
            (("환불 신청", "환불하기"), "화면", True),
            (("환불 신청", "보내는 곳 /api/refunds"), "화면", True),
            (("환불 신청",), "Refund", True),
            (("환불 신청",), "화면", False),
            ((), "Refund", False),
            (("환불",), "Refund", False),
        ):
            with self.subTest(texts=texts, label=label):
                self.assertEqual(self.one(*texts, label=label).measure()[0], ["refund"] if joined else [])

    def test_one_word_as_name_and_as_title_is_one_fact(self) -> None:
        shop = Invented()
        shop.code("Refund.tsx", "Refund")
        shop.screen("refund", "Refund", "Refund", drawn_by="Refund.tsx")
        self.assertEqual(shop.measure()[0], [])

    def test_the_component_around_the_title_is_named(self) -> None:
        found = screen_facts(self.one("환불 신청", "환불하기").rows(), [])
        self.assertEqual(found.joined["screen.refund"].code, "fn.web/Refund.tsx::Refund")
        self.assertEqual({f.kind for f in found.joined["screen.refund"].facts}, {"title", "button"})

    def test_what_was_refuted_or_is_drawn_already_is_not_joined(self) -> None:
        shop = self.one("환불 신청", "환불하기")
        pair = ("fn.web/Refund.tsx::Refund", "screen.refund")
        self.assertEqual(screen_facts(shop.rows(), [pair]).open, {})
        self.assertEqual(screen_facts(shop.rows(), [(pair[0], "screen.other")]).joined, {}, "its code is stated to draw another screen")
        shop.tables["edge"].append({"src": pair[0], "rel": "draws", "dst": pair[1], "origin": "agent", "confidence": "heuristic"})
        shop.tables["review"].append({"row_key": f"edge:{pair[0]}|draws|{pair[1]}", "round": 1, "verdict": "refuted",
                                      "row_sha256": compute_row_sha256("edge", shop.tables["edge"][-1], []), "reason": "", "reviewer_checklist_version": "1", "reviewed_at": ""})
        found = screen_facts(shop.rows(), [])
        self.assertEqual((found.joined, found.open), ({}, {"screen.refund": []}))


@NEEDS_PARSERS
class ByTheTool(InTheWiki):
    def test_a_pair_is_stored_with_a_proof_of_both_ends(self) -> None:
        self.assertIn("joined=1", self.start("환불 신청", "돌려받을 곳"))
        self.assertEqual(self.drawn(), {self.PAIR: ("extract", TOOL_CHECKED)})
        proof = [e["source"] for e in self.rows().table("evidence") if "|draws|" in e["row_key"]]
        self.assertEqual(proof, ["web", "designs"])

    def test_a_pair_falls_when_the_code_changes_its_title(self) -> None:
        self.start("환불 신청", "돌려받을 곳")
        self.code(Refund=self.page("환불 신청", "받을 계좌"))
        self.assertIn("deleted=1", self.draw())
        self.assertEqual(self.drawn(), {})


if __name__ == "__main__":
    unittest.main()
