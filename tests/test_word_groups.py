"""Word groups: whole phrases in any spacing name a concept, and its rows come up."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.domain.alignment import expand, find_named, letter_pairs, rank  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402

PHRASES = {
    "환불": {"refund"}, "부분 환불": {"partial"}, "쿠폰 할인": {"discount"}, "정지": {"stop"},
    "refund": {"refund"}, "길": {"road"},
}


def named(question: str) -> list[tuple[str, str]]:
    return [(n.words, n.phrase) for n in find_named(question, PHRASES)]


class FindNamedTest(unittest.TestCase):
    def test_spacing_and_particles_do_not_matter(self) -> None:
        for question, words in (
            ("부분 환불은 얼마?", "부분 환불"), ("부분환불이 되나요", "부분환불"), ("부분의 환불", "부분의 환불"),
            ("부분   환불받고 싶어요", "부분   환불"),
        ):
            self.assertEqual(named(question), [(words, "부분 환불")], question)
        self.assertEqual(named("쿠폰의 할인을 알려 줘"), [("쿠폰의 할인", "쿠폰 할인")])
        self.assertEqual(named("Refund는 언제"), [("Refund", "refund")])

    def test_the_longest_phrase_wins_and_a_second_mention_counts(self) -> None:
        self.assertEqual(named("부분 환불 말고 환불"), [("부분 환불", "부분 환불"), ("환불", "환불")])

    def test_a_word_inside_another_word_is_not_a_mention(self) -> None:
        self.assertEqual(named("수정지침"), [])
        self.assertEqual(named("refunds"), [])
        self.assertEqual(named("길이를 재다"), [])
        self.assertEqual(named("길 묻기"), [("길", "길")])

    def test_nothing_to_find(self) -> None:
        self.assertEqual(find_named("", PHRASES), [])
        self.assertEqual(find_named("환불", {}), [])
        self.assertEqual(find_named("환불", {"...": {"x"}}), [])


class ExpandTest(unittest.TestCase):
    def setUp(self) -> None:
        self.rows = Rows.empty()
        for key, phrase in (("refund", "환불"), ("partial", "부분 환불"), ("money_back", "money back")):
            self.rows.upsert("concept", {"key": key, "phrase": phrase, "confidence": "heuristic"})
            self.rows.upsert("node_concept", {"node_id": f"fn.{key}", "concept": key, "evidence": "", "confidence": "heuristic"})
        for src, rel, dst in (("partial", "isA", "refund"), ("refund", "synonym", "money_back")):
            self.rows.upsert("concept_rel", {"src": src, "rel": rel, "dst": dst, "evidence": "", "confidence": "heuristic"})

    def test_a_named_concept_counts_more_than_its_neighbours(self) -> None:
        found = expand("환불은 어떻게 해요?", self.rows)
        self.assertEqual(found.nodes["fn.refund"], 1.0)
        self.assertLess(found.nodes["fn.money_back"], 1.0)
        self.assertLess(found.nodes["fn.partial"], 1.0)
        self.assertIn("money", found.added)
        self.assertNotIn("money", found.typed)

    def test_the_special_case_does_not_name_the_general_one(self) -> None:
        self.assertEqual(set(expand("부분환불 되나요", self.rows).nodes), {"fn.partial"})

    def test_a_circle_of_synonyms_ends(self) -> None:
        self.rows.upsert("concept_rel", {"src": "money_back", "rel": "synonym", "dst": "partial", "evidence": "", "confidence": "heuristic"})
        self.assertEqual(set(expand("환불", self.rows).nodes), {"fn.refund", "fn.money_back", "fn.partial"})


class RankTest(unittest.TestCase):
    def test_a_typed_word_counts_more_than_an_added_one(self) -> None:
        score = rank({"typed": 3.0}, {"added": 9.0}, {})
        self.assertGreater(score["typed"], score["added"])

    def test_a_named_row_is_lifted_and_a_confirmed_one_wins_only_close_calls(self) -> None:
        score = rank({"a": 2.0, "b": 2.0, "weak": 0.2}, {}, {"b": 1.0}, {"weak", "a"})
        self.assertEqual(sorted(score, key=lambda k: -score[k]), ["b", "a", "weak"])

    def test_letter_pairs_order_the_found_rows_and_add_none(self) -> None:
        score = rank({"a": 1.0, "b": 1.0}, {}, {}, (), {"b": 5.0, "new": 9.0})
        self.assertEqual(set(score), {"a", "b"})
        self.assertGreater(score["b"], score["a"])
        self.assertEqual(letter_pairs(["반납일", "반납", "x1", "책"]), ["반납", "납일"])

    def test_no_hits(self) -> None:
        self.assertEqual(rank({}, {}, {}), {})
        self.assertEqual(rank({"a": 0.0}, {}, {}), {"a": 0.0})


if __name__ == "__main__":
    unittest.main()
