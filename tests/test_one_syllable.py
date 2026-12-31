"""A Korean word of one syllable makes a row an answer only where it is a word of its own."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.store.bigram import alone  # noqa: E402
from gungye_wiki.domain.alignment import KOREAN_PARTICLES  # noqa: E402
import test_leads  # noqa: E402
from test_leads import said, small_kb  # noqa: E402


class OneSyllableTest(unittest.TestCase):
    setUp, index, ask = test_leads.LeadsTest.setUp, test_leads.LeadsTest.index, test_leads.LeadsTest.ask

    def test_where_a_syllable_is_a_word(self) -> None:
        own = alone("비", KOREAN_PARTICLES)
        for text in ("비", "비가 온다", "내일 비는", "(비)", "비, 눈", "눈 비에서", "눈\n비"):
            self.assertTrue(own.search(text), text)
        for text in ("배송비", "배송비는 무료", "비용", "비교 준비", "택배비가", "가 나비 다", "비가온다", ""):
            self.assertFalse(own.search(text), text)

    def test_what_a_row_holds(self) -> None:
        rows = small_kb([("rule.fee", "배송비", "배송비는 삼천원"), ("rule.rain", "비 오는 날", "비가 오면 쉰다"), ("rule.said", "우천", "쉰다")], filler=30)
        said(rows, "rule.said", "비 오면")
        store = self.index(rows, "kb")
        ids = ["rule.fee", "rule.rain", "rule.said"]
        self.assertEqual(store.holders(["비"], ids, whole=True)[1], {"비": (1, {"rule.rain"})})
        self.assertEqual(store.holders(["비"], ids, True, True)[1], {"비": (2, {"rule.rain", "rule.said"})})
        self.assertEqual(store.holders(["비"], ids)[1], {"비": (2, {"rule.fee", "rule.rain"})})
        self.assertEqual(store.holders(["배송비", "오"], ids, whole=True)[1]["배송비"], (1, {"rule.fee"}))

    def test_a_part_of_another_word_is_shown_as_weak(self) -> None:
        rows = small_kb([("rule.fee", "배송비", "배송비는 삼천원"), ("rule.pay", "환급", "돈을 돌려준다")], filler=30)
        store = self.index(rows, "kb")
        done = self.ask(store, "내일 서울 비 와?")[0]
        self.assertEqual((done.result, [n["id"] for n in done.bundle["s1"]["items"]]), ("weak", ["rule.fee"]))
        done = self.ask(store, "되돌려줄 돈 계산하는 데가 어디지")[0]
        self.assertEqual((done.result, [n["id"] for n in done.bundle["s1"]["items"]]), ("found", ["rule.pay"]))

    def test_only_the_mark_changes_and_not_the_order(self) -> None:
        # Both rows are answers by `환불 기간`; the syllable inside `배송비` counts for the order as it always did.
        rows = small_kb([("rule.a", "환불 기간", "환불 기간"), ("rule.b", "환불 기간", "환불 기간 배송비")], filler=30)
        store = self.index(rows, "kb")
        real = store.holders
        question = "비 환불 기간"
        shown = []
        for whole in (True, False):
            store.holders = lambda words, ids, said=False, only=False, whole=whole: real(words, ids, said, only and whole)
            shown.append([(n["id"], n["score"]) for n in self.ask(store, question)[0].bundle["s1"]["items"]])
        self.assertEqual(len(shown[0]), 2)
        self.assertEqual(shown[0], shown[1])


if __name__ == "__main__":
    unittest.main()
