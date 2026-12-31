"""Which code draws a screen, as a model answers it: a candidate, or none of these. All designs and code are invented."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.living_codec import WikiCodec
from gungye_wiki.adapters.store.sqlite_store import faults_of
from gungye_wiki.application.draws_uc import _Writer
from gungye_wiki.application.gateway import apply_gateway_changes, record_none
from gungye_wiki.application.review_uc import gap_fillers
from gungye_wiki.application.screen_gaps_uc import open_screens, prepare_no_screen, prepare_screen_fill, settled_answers
from gungye_wiki.domain.model import TOOL_CHECKED, Change, Rows
from gungye_wiki.domain.node_id import new_id
from gungye_wiki.domain.row_hash import row_key_for_row
from gungye_wiki.domain.screen_facts import drawn_pairs, screen_facts
from gungye_wiki.ports.rows import Why
from scripts import review
from tests.invented_screens import Invented
from tests.test_route_map import NEEDS_PARSERS
from tests.test_several_packs import shipped
from tests.wiki_of_a_screen import InTheWiki

PACK = shipped("code-repo", "ui-design")


class KeptAnswers(unittest.TestCase):
    """What becomes of "none of these" when the originals change."""

    def answered(self) -> tuple[Invented, str]:
        shop = Invented()
        shop.code("Refund.tsx", "환불 신청")
        shop.screen("refund", "환불", "환불 신청")
        gap = new_id("gap", "designs", "#screen:screen.refund")
        shop._node(gap, "gap", "", {"kind": "screen", "state": "none", "candidates": json.dumps(["fn.web/Refund.tsx::Refund"])},
                   "designs", {"file": "refund.unit.md"})
        shop.tables["node"][-1] |= {"origin": "agent", "confidence": "heuristic"}
        return shop, gap

    def settled(self, shop: Invented) -> list[tuple[str, str]]:
        rows = shop.rows()
        return [(c.op, json.loads(c.row["attrs_json"])["state"] if c.table == "node" else c.table)
                for c in settled_answers(rows, screen_facts(rows, []))]

    def test_it_stands_while_nothing_changed(self) -> None:
        shop, _ = self.answered()
        self.assertEqual(self.settled(shop), [])
        self.assertEqual(open_screens(shop.rows(), PACK, {}), [])

    def test_another_candidate_or_another_design_asks_again(self) -> None:
        shop, _ = self.answered()
        shop.code("Money.tsx", "환불 신청")
        self.assertEqual(self.settled(shop), [("upsert", "open")])
        self.assertEqual([len(g["candidates"]) for g in open_screens(shop.rows(), PACK, {})], [2])
        shop, gap = self.answered()
        next(e for e in shop.tables["evidence"] if e["row_key"] == "node:screen.refund")["anchor_json"] = '{"sha256":"new"}'
        self.assertEqual(self.settled(shop), [("upsert", "open"), ("upsert", "evidence")])

    def test_it_goes_with_its_screen(self) -> None:
        shop, _ = self.answered()
        for table, column in (("node", "id"), ("evidence", "row_key"), ("chunk_node", "node_id")):
            shop.tables[table] = [r for r in shop.tables[table] if r[column] not in ("screen.refund", "node:screen.refund")]
        self.assertEqual([op for op, _ in self.settled(shop)], ["delete", "delete"])


class Written(unittest.TestCase):
    """The answers in the form in which the gateway takes and keeps them."""

    PAIR = ("fn.web/Refund.tsx::Refund", "screen.refund")

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dumps, self.codec = str(Path(folder.name) / "dumps"), WikiCodec()
        shop = Invented()
        shop.code("Refund.tsx", "환불 신청", buttons=(("환불하기", "/api/refunds"),))
        shop.screen("refund", "환불", "환불 신청")
        for source, kind in (("web", "code"), ("designs", "design")):
            shop.tables.setdefault("source", []).append({
                "name": source, "kind": kind, "location": f"../{source}", "main_branch": None, "settings_json": "{}"})
        self.rows = shop.rows()
        self.codec = self.codec.that_takes(self.dumps, self.rows)
        self.gap = open_screens(self.rows, PACK, {})[0]["id"]

    def lines(self, first: int = 2) -> list[dict]:
        return [{"kind": "code", "source": "web", "locator_json": json.dumps({"path": "Refund.tsx", "line": first, "line_end": 40}), "anchor_json": "{}"}]

    def apply(self, changes: list[Change], **options: bool) -> Rows:
        rows, result = apply_gateway_changes(self.rows, changes, PACK, faults_of, **options)
        self.assertTrue(result.ok, result.error)
        return rows

    def test_the_tool_stores_a_pair_with_the_proof_of_each_fact(self) -> None:
        view = next(r for r in self.rows.table("chunk") if r["chunk_id"] == "chk.refund")
        view["text"] += "\n- 환불하기"
        ((screen, found),) = screen_facts(self.rows, drawn_pairs(self.rows)).joined.items()
        writer = _Writer(self.rows, {}, None)  # nothing is anchored anew: the stored proof is cited
        writer.agreed(screen, found)
        self.rows = self.apply(writer.changes, by_tool=True)
        (edge,) = [e for e in self.rows.table("edge") if e["rel"] == "draws"]
        self.assertEqual((edge["src"], edge["dst"], edge["origin"], edge["confidence"]), (*self.PAIR, "extract", TOOL_CHECKED))
        proof = [(e["source"], json.loads(e["locator_json"])) for e in self.rows.table("evidence") if "|draws|" in e["row_key"]]
        self.assertEqual(proof, [
            ("web", {"path": "Refund.tsx", "line": 5, "line_end": 5}), ("web", {"path": "Refund.tsx", "line": 9, "line_end": 9}),
            ("designs", {"file": "refund.unit.md"})])
        self.assertEqual(open_screens(self.rows, PACK, {}), [])
        key = "edge:" + "|".join((self.PAIR[0], "draws", self.PAIR[1]))
        self.assertEqual(_Writer(self.rows, {}, None).take_away(set(), set()), ([], []), "the code was not read this time")
        self.assertEqual(_Writer(self.rows, {"web": None}, None).take_away(set(), set()), ([key], []))

    def test_a_choice_brings_the_proof_of_both_originals_and_its_gap(self) -> None:
        row = {"src": self.PAIR[0], "rel": "draws", "dst": self.PAIR[1], "origin": "agent", "confidence": "heuristic"}
        cited, found, problem = prepare_screen_fill(self.rows, PACK, self.gap, row, self.lines())
        self.assertEqual((problem, {e["source"] for e in cited}), ("", {"web", "designs"}))
        key = row_key_for_row("edge", row)
        rows = self.apply(
            [Change("upsert", "edge", row), *(Change("upsert", "evidence", {"row_key": key, "seq": n, **e}) for n, e in enumerate(cited, 1))])
        self.rows = rows
        rows = self.apply(found, by_tool=True)
        self.assertEqual(gap_fillers(rows), {key})
        self.assertEqual(open_screens(rows, PACK, {}), [])

    def test_a_choice_is_refused_without_a_line_of_its_code_or_outside_the_candidates(self) -> None:
        row = {"src": self.PAIR[0], "rel": "draws", "dst": self.PAIR[1]}
        self.assertIn("add --evidence", prepare_screen_fill(self.rows, PACK, self.gap, row, [])[2])
        self.assertIn("one of its candidates", prepare_screen_fill(self.rows, PACK, self.gap, {**row, "src": "mod.web/Other.tsx"}, self.lines())[2])

    def test_none_of_these_is_a_row_that_waits_for_a_review(self) -> None:
        self.assertIn("add --evidence", prepare_no_screen(self.rows, PACK, self.gap, [])[2])
        among, found, problem = prepare_no_screen(self.rows, PACK, self.gap, self.lines())
        self.assertEqual((among, problem), ([self.PAIR[0]], ""))
        with self.codec.change(self.dumps) as unit:
            unit.become(self.rows, of=unit.mark())
            unit.keep(Why(whole=True))
        done = record_none(self.codec, self.dumps, PACK, faults_of, self.gap, among, found)
        self.assertTrue(done.ok, done.error)
        with self.codec.look(self.dumps) as look:
            rows = look.everything()
        row = rows.get("node", (self.gap,))
        self.assertEqual((row["origin"], row["confidence"]), ("agent", "heuristic"))
        self.assertEqual(gap_fillers(rows), {f"node:{self.gap}"})
        self.assertEqual(open_screens(rows, PACK, {}), [])


@NEEDS_PARSERS
class ByAModel(InTheWiki):
    def test_the_choice_cites_both_originals_and_waits_for_a_review(self) -> None:
        self.start("환불 신청")
        (gap,) = self.fillable()
        row = json.dumps({**gap["fill"]["row"], "src": self.PAIR[0]})
        code, said = self.answer("edge", gap, "--json", row, "--evidence", "web:Refund.tsx:1-3")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.drawn(), {self.PAIR: ("agent", "heuristic")})
        self.assertEqual({e["source"] for e in self.rows().table("evidence") if "|draws|" in e["row_key"]}, {"web", "designs"})
        self.assertIn(self.PAIR[0], self.ok(review, "next", "--filled", "--kb", str(self.kb)))

    def test_a_choice_without_a_line_of_the_code_is_refused(self) -> None:
        self.start("환불 신청")
        (gap,) = self.fillable()
        code, said = self.answer("edge", gap, "--json", json.dumps({**gap["fill"]["row"], "src": self.PAIR[0]}))
        self.assertEqual(code, 1, said)
        self.assertIn("add --evidence", said)

    def test_a_code_that_is_no_candidate_is_refused(self) -> None:
        self.start("환불 신청")
        (gap,) = self.fillable()
        row = json.dumps({**gap["fill"]["row"], "src": "fn.web/Refund.tsx::Page"})
        code, said = self.answer("edge", gap, "--json", row, "--evidence", "web:Refund.tsx:4")
        self.assertEqual(code, 1, said)
        self.assertEqual(self.drawn(), {})

    def test_none_of_these_is_kept_and_not_asked_again(self) -> None:
        self.start("환불 신청")
        (gap,) = self.fillable()
        code, said = self.answer("none", gap, "--evidence", "web:Refund.tsx:1-3")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.fillable(), [])


if __name__ == "__main__":
    unittest.main()
