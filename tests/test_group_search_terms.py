"""Calculated group terms find members and survive only while their group is unchanged."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401

from gungye_wiki.domain.alignment import expand  # noqa: E402
from gungye_wiki.application.words_uc import word_changes  # noqa: E402
from gungye_wiki.domain.grouping import Group, without_calculated  # noqa: E402
from gungye_wiki.domain.model import Change  # noqa: E402
from scripts import build as build_cli, group as group_cli, query as query_cli  # noqa: E402
from tests.test_groups_store import A, B, C, D, ORDERS, PACK, GroupCase  # noqa: E402


class GroupSearchTerms(GroupCase):
    def test_search_concept_points_to_all_members_without_edges(self) -> None:
        self.assertTrue(self.group().ok)
        code, said = self.cli(group_cli, "--term-for", ORDERS, "--suggest", "주문 처리 묶음")
        self.assertEqual(code, 0, said)
        rows = self.rows()
        self.assertEqual(rows.get("term", ("주문 처리 묶음", f"say.{ORDERS}"))["confidence"], "heuristic")
        view = without_calculated(rows, PACK)
        for word in ("주문 처리 묶음", f"say.{ORDERS}"):
            self.assertEqual(set(expand(word, view).nodes), {A, B})
        self.assertFalse(any(e["rel"] == "groups" for e in view.table("edge")))
        code, said = self.cli(build_cli)
        self.assertEqual(code, 0, said)
        code, said = self.cli(query_cli, "주문 처리 묶음", "--json")
        self.assertEqual(code, 0, said)
        self.assertIn(A, said)
        self.assertIn(B, said)

    def test_candidate_terms_are_stable_and_include_member_words(self) -> None:
        from gungye_wiki.domain.grouping import group_search_terms

        self.assertTrue(self.group().ok)
        changes, _, errors = word_changes(self.rows(), PACK, {A: ["배송 정산"]}, "")
        self.assertFalse(errors)
        self.tool(*changes)
        candidates = group_search_terms(self.rows(), PACK)
        self.assertIn("배송 정산", candidates[ORDERS])
        self.assertIn("orders", candidates[ORDERS])
        self.assertEqual(tuple(sorted(set(candidates[ORDERS]))), candidates[ORDERS])

    def test_regroup_preserves_current_terms_then_clears_changed_terms_and_links(self) -> None:
        self.assertTrue(self.group().ok)
        self.assertEqual(self.cli(group_cli, "--term-for", ORDERS, "--suggest", "주문 조회")[0], 0)
        self.assertFalse(self.group().written)

        def changed(nodes, edges, seed=0):
            return "by-file", "1", [Group("orders.py", "orders.py", (A, B, C, D))]

        result = self.group(changed)
        self.assertTrue(result.ok, result.error)
        self.assertIn(f"주문 조회 ({ORDERS})", result.words)
        rows = self.rows()
        self.assertIsNone(rows.get("concept", (f"say.{ORDERS}",)))
        self.assertFalse(any(link["concept"] == f"say.{ORDERS}" for link in rows.table("node_concept")))

    def test_clear_removes_named_group_links_and_keeps_shared_concept(self) -> None:
        self.assertTrue(self.group().ok)
        self.tool(
            Change("upsert", "concept", {"key": "checkout", "phrase": "checkout", "confidence": "heuristic"}),
            Change("upsert", "node_concept", {"node_id": ORDERS, "concept": "checkout", "evidence": "", "confidence": "heuristic"}),
        )
        code, said = self.cli(group_cli, "--clear")
        self.assertEqual(code, 0, said)
        self.assertIsNone(self.rows().get("node_concept", (ORDERS, "checkout")))
        self.assertIsNotNone(self.rows().get("concept", ("checkout",)))
