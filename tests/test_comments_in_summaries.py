"""The comment above a function stands in the summary of its row, and no review is lost or undone by that."""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.application.review_uc import add_review_verdict  # noqa: E402
from gungye_wiki.domain.definition_text import MOST_ALIKE  # noqa: E402
from gungye_wiki.domain.refuted import refuted_rows  # noqa: E402
from tests.test_map_write import CLOCK, LOAD_ANY, LOAD_ORDER, PACK, WEB, WEB_FN, MapCase, commit  # noqa: E402

FILE = ("web", "src/orders.ts")
PLAIN = "function loadOrder in src/orders.ts"
KEY = f"node:{WEB_FN}"


class SummaryCase(MapCase):
    def summary(self) -> str:
        return self.rows().get("node", (WEB_FN,))["summary"]

    def grade(self) -> str:
        return self.rows().get("node", (WEB_FN,))["confidence"]

    def draw_with(self, comment: str, **parts: object):
        return self.draw(defined={FILE: (replace(LOAD_ORDER, comment=comment), LOAD_ANY)}, **parts)

    def refute(self) -> None:
        done = add_review_verdict(self.codec, CLOCK, self.dumps, PACK, faults_of, row_key=KEY, verdict="refuted", reason="it is not this one")
        self.assertTrue(done.ok, done.error)


class TestReviews(SummaryCase):
    def test_a_confirmed_row_stays_confirmed_when_a_comment_is_found(self) -> None:
        self.draw()
        self.approve(KEY)
        done = self.draw_with("Shows one order")
        self.assertEqual((self.grade(), self.summary()), ("confirmed", PLAIN))
        self.assertTrue(self.check("C9").ok)
        self.assertEqual(done.without_comment, (KEY,))

    def test_a_refuted_row_stays_refuted_when_a_comment_is_found(self) -> None:
        self.draw()
        self.refute()
        self.assertIn(KEY, refuted_rows(self.rows()))
        done = self.draw_with("Shows one order")
        self.assertIn(KEY, refuted_rows(self.rows()))
        self.assertEqual(self.summary(), PLAIN)
        self.assertEqual(done.without_comment, (KEY,))

    def test_a_refuted_row_with_a_comment_stays_refuted(self) -> None:
        self.draw_with("Shows one order")
        self.refute()
        done = self.draw_with("Shows one order")
        self.assertIn(KEY, refuted_rows(self.rows()))
        self.assertEqual((done.without_comment, done.reworded), ((), ()))

    def test_a_changed_comment_needs_a_new_review_and_is_told(self) -> None:
        self.draw_with("Shows one order")
        self.approve(KEY)
        self.assertEqual(self.draw_with("Shows one order").reworded, ())
        self.assertEqual(self.grade(), "confirmed")
        done = self.draw_with("Shows an order and its lines")
        self.assertEqual(done.reworded, (KEY,))
        self.assertEqual((self.grade(), self.summary()), ("tool-checked", f"{PLAIN} /** Shows an order and its lines */"))
        self.assertIn(f"although a review passed: {KEY}", self.check("C9").detail)

    def test_a_reviewed_row_gets_the_comment_when_its_code_changes(self) -> None:
        self.draw()
        self.approve(KEY)
        commit(self.root / "web", {"src/orders.ts": WEB.replace("/orders/${id}", "/orders/${id}?all")})
        done = self.draw_with("Shows one order")
        self.assertEqual((self.grade(), self.summary()), ("tool-checked", f"{PLAIN} /** Shows one order */"))
        self.assertEqual(done.without_comment, ())

    def test_a_reviewed_comment_stays_when_more_functions_get_the_same_one(self) -> None:
        self.draw_with("Handles it")
        self.approve(KEY)
        others = tuple(replace(LOAD_ANY, qualname=f"other{n}", comment="Handles it") for n in range(MOST_ALIKE))
        done = self.draw(defined={FILE: (replace(LOAD_ORDER, comment="Handles it"), *others)})
        self.assertEqual((self.grade(), self.summary()), ("confirmed", f"{PLAIN} /** Handles it */"))
        self.assertEqual(done.reworded, ())

    def test_a_comment_that_is_gone_needs_a_new_review_and_is_told(self) -> None:
        self.draw_with("Shows one order")
        self.approve(KEY)
        done = self.draw_with("")
        self.assertEqual((done.reworded, self.grade(), self.summary()), ((KEY,), "tool-checked", PLAIN))

    def test_a_second_map_changes_nothing(self) -> None:
        for judge in (self.approve, lambda key: self.refute()):
            self.draw()
            judge(KEY)
            self.draw_with("Shows one order")
            before = self.rows().to_dict()
            self.draw_with("Shows one order")
            self.assertEqual(self.rows().to_dict(), before)


class TestSummary(SummaryCase):
    def test_the_comment_follows_the_code(self) -> None:
        self.draw_with("Shows one order")
        self.assertEqual((self.grade(), self.summary()), ("tool-checked", f"{PLAIN} /** Shows one order */"))
        self.draw_with("Shows two orders")
        self.assertEqual(self.summary(), f"{PLAIN} /** Shows two orders */")
        self.draw_with("")
        self.assertEqual(self.summary(), PLAIN)

    def test_a_file_whose_definitions_were_not_read_keeps_the_comment(self) -> None:
        self.draw_with("Shows one order")
        self.draw()
        self.assertEqual(self.summary(), f"{PLAIN} /** Shows one order */")

    def test_words_of_a_person_or_an_ai_stay(self) -> None:
        row = {"id": WEB_FN, "type": "function", "label": "loadOrder", "summary": "Opens the order page", "origin": "agent",
               "confidence": "heuristic", "attrs_json": '{"path":"src/orders.ts","symbol":"loadOrder"}'}
        self.draw()
        where = [{k: e[k] for k in ("kind", "source", "locator_json", "anchor_json")}
                 for e in self.rows().table("evidence") if e["row_key"] == KEY]
        done = self.record(row, "node", where)
        self.assertTrue(done.ok, done.error)
        self.draw_with("Shows one order")
        self.assertEqual(self.summary(), "Opens the order page")
        self.approve(KEY)
        commit(self.root / "web", {"src/orders.ts": WEB.replace("/orders/${id}", "/orders/${id}?all")})
        done = self.draw_with("Shows one order")
        self.assertEqual((self.grade(), self.summary()), ("heuristic", "Opens the order page"))
        self.assertIn(KEY, done.lowered)

    def test_the_same_words_above_many_functions_are_left_out(self) -> None:
        for more, kept in ((MOST_ALIKE - 1, True), (MOST_ALIKE, False)):
            others = tuple(replace(LOAD_ANY, qualname=f"other{n}", comment="Handles it") for n in range(more))
            self.draw(defined={FILE: (replace(LOAD_ORDER, comment="Handles it"), *others)})
            self.assertEqual(self.summary(), f"{PLAIN} /** Handles it */" if kept else PLAIN)


if __name__ == "__main__":
    unittest.main()
