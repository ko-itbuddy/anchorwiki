"""Word groups: whole phrases in any spacing name a concept, and its rows come up."""

from __future__ import annotations

import random
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.domain.alignment import expand, find_named, letter_pairs, rank  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402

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


class TestOnlyWhatIsNamed(unittest.TestCase):
    """A question reads the concepts it names, and finds the same as with all of them."""

    WORDS = ["환불", "환불 기간", "부분 환불", "자동결제", "refund", "refund policy", "배송", "배송비", "반납", "대출", "a", "회원_등급", "취소"]
    ENDS = ["", "", "은", "를", "에서", "받고", "이", " ", "?", "기한"]

    def test_as_with_all_rows(self) -> None:
        rnd = random.Random(5)
        concepts = [f"c_{i}" for i in range(30)]
        rows = Rows.empty()
        fact = {"evidence": "x", "confidence": "confirmed"}
        node = dict(type="function", label="n", summary="", attrs_json='{"path": "a.py", "symbol": "a"}', origin="agent", confidence="heuristic")
        rows.set_table("node", [dict(node, id=f"fn.{i}", label=f"cancel_{i}") for i in range(20)])
        rows.set_table("concept", [{"key": c, "phrase": rnd.choice(self.WORDS), "confidence": "confirmed"} for c in concepts]
                       + [{"key": f"say.fn.{i}", "phrase": f"fn.{i}", "confidence": "heuristic"} for i in range(5)])
        terms = {(rnd.choice(self.WORDS), rnd.choice([*concepts, *(f"say.fn.{i}" for i in range(5))])) for _ in range(60)}
        rows.set_table("term", [dict(fact, term=t, concept=c, origin="agent", confidence=rnd.choice(["confirmed", "heuristic"])) for t, c in sorted(terms)])
        rels = {(rnd.choice(concepts), rnd.choice(["synonym", "isA"]), rnd.choice(concepts)) for _ in range(25)}
        rows.set_table("concept_rel", [dict(fact, src=s, rel=r, dst=d) for s, r, d in sorted(rels) if s != d])
        links = {(f"fn.{rnd.randrange(20)}", rnd.choice(concepts)) for _ in range(40)} | {(f"fn.{i}", f"say.fn.{i}") for i in range(5)}
        rows.set_table("node_concept", [dict(fact, node_id=n, concept=c) for n, c in sorted(links)])
        with tempfile.TemporaryDirectory() as tmp:
            store = SqliteStore(str(Path(tmp) / "x.db"))
            store.rebuild(rows, TomlPackLoader().load(str(ROOT / "packs" / "code-repo")), "x")
            fewer = named = 0
            for _ in range(300):
                asked = "".join(rnd.choice([*self.WORDS, "cancel", "전혀"]) + rnd.choice(self.ENDS) + rnd.choice([" ", " ", ""]) for _ in range(rnd.randint(1, 4)))
                some = store.concepts_in(asked)
                found = expand(asked, some, store.term_rules)
                self.assertEqual(found, expand(asked, rows, store.term_rules()), asked)
                self.assertEqual(list(found.nodes), list(expand(asked, rows, store.term_rules()).nodes), asked)
                named += bool(found.nodes)
                fewer += len(some.table("concept")) < len(rows.table("concept"))
            self.assertGreater(named, 200)
            self.assertGreater(fewer, 200)


if __name__ == "__main__":
    unittest.main()
