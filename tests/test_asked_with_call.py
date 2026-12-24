"""Who "calls" a thing: what calls it, what shows it as a component, and for an address what requests it."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.domain.relations import IN, OUT, asked_for, grouped, lines_of_relations  # noqa: E402

LABELS = {"reads": "읽기", "writes": "쓰기", "calls": "호출", "uses_component": "컴포넌트 사용", "requests": "API 호출",
          "routes": "처리"}


def entry(rel: str, way: str, name: str, **more) -> dict:
    return {"rel": rel, "direction": way, "why": "", "item": {"id": name}, **more}


def listed(question: str, name: str, entries: list, labels: dict = LABELS) -> list[tuple[str, str, bool, list[str]]]:
    """(relation, direction, asked for, names) of each list of the answer."""
    asked = asked_for(question, name, [name], labels)
    return [(g["rel"], g["direction"], g["asked"], [i["id"] for i in g["items"]]) for g in grouped(entries, asked, labels)]


class Calls(unittest.TestCase):
    def test_an_address_lists_every_request_from_every_source(self) -> None:
        entries = [entry("requests", IN, "web.load"), entry("requests", IN, "admin.load"), entry("routes", OUT, "handler")]
        self.assertEqual(listed("`/api/orders`는 어디서 불러?", "/api/orders", entries), [
            ("requests", IN, True, ["web.load", "admin.load"]), ("routes", OUT, False, ["handler"])])

    def test_a_component_is_called_by_those_that_show_it(self) -> None:
        entries = [entry("calls", OUT, "loadCart"), entry("uses_component", IN, "CartPage")]
        self.assertEqual(listed("누가 CartList를 불러?", "CartList", entries), [
            ("uses_component", IN, True, ["CartPage"]), ("calls", OUT, False, ["loadCart"])])

    def test_what_a_page_calls_shows_what_it_shows_and_not_what_it_requests_alone(self) -> None:
        entries = [entry("uses_component", OUT, "CartList"), entry("requests", OUT, "GET /api/cart")]
        self.assertEqual(listed("CartPage는 뭘 불러?", "CartPage", entries), [
            ("uses_component", OUT, True, ["CartList"]), ("requests", OUT, False, ["GET /api/cart"])])

    def test_calls_come_first_then_components_then_requests(self) -> None:
        entries = [entry("requests", IN, "r"), entry("uses_component", IN, "page"), entry("calls", IN, "helper")]
        self.assertEqual([g[0] for g in listed("who calls Card?", "Card", entries)], ["calls", "uses_component", "requests"])

    def test_nobody_is_said_only_when_no_list_has_a_row(self) -> None:
        self.assertEqual(listed("누가 pay를 불러?", "pay", [entry("calls", OUT, "log")]), [
            ("calls", IN, True, []), ("calls", OUT, False, ["log"])])

    def test_a_function_without_components_and_requests_is_answered_as_before(self) -> None:
        entries = [entry("calls", OUT, "log")]
        self.assertEqual(listed("pay 호출", "pay", entries), [("calls", IN, True, []), ("calls", OUT, True, ["log"])])

    def test_a_relation_of_ones_own_under_calls_still_answers(self) -> None:
        entries = [entry("notifies", IN, "job", under="calls")]
        self.assertEqual(listed("누가 pay를 불러?", "pay", entries, {**LABELS, "notifies": "알림"}), [
            ("notifies", IN, True, ["job"])])


class Uses(unittest.TestCase):
    def test_the_words_that_ask_who_uses_a_component(self) -> None:
        entries = [entry("uses_component", IN, "CartPage"), entry("calls", OUT, "loadCart")]
        for question in ("CartList 어디서 써?", "CartList를 사용하는 곳", "CartList를 보여 주는 화면은?", "CartList를 그리는 곳",
                         "CartList는 어디에서 사용되나", "where is CartList used?", "what renders CartList?",
                         "which pages show CartList?", "who uses CartList?"):
            with self.subTest(question):
                found = listed(question, "CartList", entries)
                self.assertEqual(found[0], ("uses_component", IN, True, ["CartPage"]))
                self.assertEqual([g for g in found if not g[3]], [])  # no "0" beside what answers

    def test_what_a_component_uses(self) -> None:
        entries = [entry("uses_component", IN, "App"), entry("uses_component", OUT, "CartList")]
        self.assertEqual(listed("CartPage가 사용하는 부품은?", "CartPage", entries)[0], ("uses_component", OUT, True, ["CartList"]))

    def test_the_names_of_the_lists(self) -> None:
        entries = [entry("uses_component", IN, "a"), entry("uses_component", OUT, "b")]
        groups = grouped(entries, {}, LABELS)
        items = [{**g, "items": [{"id": i["id"], "place": "", "confidence": "heuristic"} for i in g["items"]]} for g in groups]
        one = {"id": "x", "label": "X", "type": "function", "place": "", "confidence": "heuristic", "groups": items}
        said = "\n".join(lines_of_relations([one], lambda _: "-", korean=True))
        self.assertIn("이 부품을 사용하는 곳 (`uses_component`): 1개", said)
        self.assertIn("이것이 사용하는 부품 (`uses_component`): 1개", said)

    def test_a_table_is_asked_about_as_before(self) -> None:
        entries = [entry("writes", IN, "save"), entry("reads", IN, "load")]
        for question in ("orders 테이블 어디서 써?", "orders 테이블을 사용하는 곳", "show me the orders table"):
            with self.subTest(question):
                found = listed(question, "orders", entries)
                self.assertNotIn("uses_component", [g[0] for g in found])
        self.assertEqual(listed("orders 테이블 어디서 써?", "orders", entries), [
            ("writes", IN, True, ["save"]), ("reads", IN, False, ["load"])])

    def test_a_request_to_show_is_no_question_about_components(self) -> None:
        for question in ("CartList 보여 주세요", "show me CartList", "show CartList"):
            with self.subTest(question):
                self.assertNotIn("uses_component", asked_for(question, "CartList", ["CartList"], LABELS))


if __name__ == "__main__":
    unittest.main()
