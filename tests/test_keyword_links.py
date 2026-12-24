"""Links by name: which are made, what is left alone, and that nothing is written twice."""

from __future__ import annotations

import unittest

import tests  # noqa: F401
from kagkit.domain.keyword_links import BY_NAME, NOTHING, Limits, attach
from kagkit.domain.model import Rows

LIMITS = Limits(frozenset({"module", "class", "function", "policy_rule"}))
PREFIX = {"module": "mod", "class": "cla", "function": "fn"}


def node(kind: str, path: str, name: str = "") -> dict[str, object]:
    return {"id": f"{PREFIX[kind]}.shop/{path}" + (f"::{name}" if name else ""), "type": kind, "label": name or path.rsplit("/", 1)[-1],
            "summary": "", "attrs_json": "{}", "origin": "extract", "confidence": "tool-checked"}


def book(rows: Rows, **words: str) -> Rows:
    for keyword, some in words.items():
        key = NOTHING if keyword == "nothing" else keyword
        rows.upsert("concept", {"key": key, "phrase": keyword.replace("_", " "), "confidence": "heuristic"})
        for word in some.split(","):
            rows.upsert("term", {"term": word.strip(), "concept": key, "origin": "agent", "evidence": "", "confidence": "heuristic"})
    return rows


def link(rows: Rows, node_id: str, keyword: str, evidence: str) -> None:
    rows.upsert("node_concept", {"node_id": node_id, "concept": keyword, "evidence": evidence, "confidence": "heuristic"})


def linked(rows: Rows) -> set[tuple[str, str]]:
    return {(r["node_id"].split("/", 1)[-1], r["concept"]) for r in rows.table("node_concept")}


def written(rows: Rows, before: Rows | None = None) -> Rows:
    old = before or Rows.empty()
    changed = {(t, k) for t in ("node", "concept", "term") for k, r in rows.by_key(t).items() if old.by_key(t).get(k) != r}
    changed |= {("node", k) for k in old.by_key("node") if k not in rows.by_key("node")}
    return attach(old, rows, frozenset(changed), limits=LIMITS)


class LinksByName(unittest.TestCase):
    def shop(self, *nodes: dict[str, object]) -> Rows:
        rows = book(Rows.empty(), refund="환불, refund, money back, cancel payment", order="주문, order", partial_refund="partial refund", nothing="amount")
        for one in nodes:
            rows.upsert("node", one)
        return rows

    def test_differing_words_lead_to_one_keyword(self) -> None:
        for name in ("undo_refund", "undoRefund", "UNDO_REFUND", "refunds", "moneyBack", "cancel_payment"):
            self.assertEqual({(f"a.py::{name}", "refund")}, linked(written(self.shop(node("function", "a.py", name)))), name)

    def test_a_word_that_leads_nowhere_makes_nothing(self) -> None:
        rows = written(self.shop(node("function", "a.py", "settle_amount"), node("function", "a.py", "reorder")))
        self.assertEqual((set(), 4), (linked(rows), len(rows.table("concept"))))

    def test_the_longest_word_counts(self) -> None:
        self.assertEqual({("a.py::partialRefund", "partial_refund")}, linked(written(self.shop(node("function", "a.py", "partialRefund")))))

    def test_what_stands_at_the_file_is_not_said_again(self) -> None:
        by_name = written(self.shop(node("module", "refunds.py"), node("function", "refunds.py", "check_refund")))
        self.assertEqual({("refunds.py", "refund")}, linked(by_name))
        some = [node("function", "desk.py", f"refund_{n}") for n in "abc"]
        self.assertEqual({("desk.py", "refund")}, linked(written(self.shop(node("module", "desk.py"), *some))))
        self.assertEqual({(f"desk.py::refund_{n}", "refund") for n in "ab"}, linked(written(self.shop(node("module", "desk.py"), *some[:2]))))

    def test_tests_get_none(self) -> None:
        self.assertEqual(set(), linked(written(self.shop(node("function", "tests/test_a.py", "refund")))))

    def test_a_korean_title(self) -> None:
        rule = {**node("function", "x.py", "x"), "id": "rule.late", "type": "policy_rule", "label": "늦은 환불은 안 됨"}
        self.assertEqual({("rule.late", "refund")}, linked(written(self.shop(rule))))

    def test_the_second_time_writes_nothing(self) -> None:
        first = written(self.shop(node("module", "refunds.py"), node("function", "a.py", "refund")))
        self.assertIs(first, written(first))
        self.assertIs(first, written(first, first))

    def test_a_new_name_and_a_new_word(self) -> None:
        first = written(self.shop(node("function", "a.py", "refund")))
        renamed = first.copy()
        renamed.upsert("node", {**node("function", "a.py", "refund"), "label": "order"})
        after = written(renamed, first)
        self.assertEqual({("a.py::refund", "order")}, linked(after))
        self.assertEqual([BY_NAME + "order"], [r["evidence"] for r in after.table("node_concept")])
        old = written(self.shop(node("function", "a.py", "chargeback")))
        self.assertEqual(set(), linked(old))
        self.assertEqual({("a.py::chargeback", "refund")}, linked(written(book(old.copy(), refund="chargeback"), old)))

    def test_links_of_people_and_judged_ones_stay(self) -> None:
        first = self.shop(node("function", "a.py", "charge"), node("function", "a.py", "refund"))
        link(first, "fn.shop/a.py::charge", "order", "agent: takes the money of an order")
        first = written(first)
        renamed = first.copy()
        for name in ("charge", "refund"):
            renamed.upsert("node", {**node("function", "a.py", name), "label": "other"})
        self.assertEqual({("a.py::charge", "order")}, linked(written(renamed, first)))
        renamed.upsert("review", {"row_key": "node_concept:fn.shop/a.py::refund|refund", "round": 1, "verdict": "refuted", "row_sha256": "x",
                                  "reason": "x", "reviewer_checklist_version": "1", "reviewed_at": "2026-12-24"})
        self.assertEqual({("a.py::charge", "order"), ("a.py::refund", "refund")}, linked(written(renamed, first)))


if __name__ == "__main__":
    unittest.main()
