"""A list of callers says what it does not hold: calls that no tool could tie."""

from __future__ import annotations

import unittest
from typing import Any

import tests  # noqa: F401  (settings of the test run)
from kagkit.application.open_ends_uc import add_open_ends
from kagkit.domain.relations import lines_of_relations
from tests.test_how_far_it_looked import Wiki
from tests.test_look_before_a_change import PACK, ask

JAVA = "function.shop/a.java::"
FIND, PAGE = f"{JAVA}Orders.find", f"{JAVA}Page.show"
LOST = {"source": "shop", "rel": "calls", "reason": "call-unresolved", "waits": 3, "candidates": "[]"}


def asked(question: str, one: str, links: list[tuple[str, str, str]], gaps: tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    store = Wiki({}, [dict(gap) for gap in gaps])
    for end in {one, *(end for a, _, b in links for end in (a, b))}:
        store.nodes[end] = {"id": end, "type": end.split(".")[0], "label": end.rpartition("::")[2], "attrs_json": "{}", "confidence": "tool-checked"}
    store.edges = links
    found, = ask(question, [one], store)
    add_open_ends([found], store, PACK, dict)
    return found


def callers(one: dict[str, Any]) -> dict[str, Any]:
    return next(g for g in one["groups"] if (g["rel"], g["direction"]) == ("calls", "in"))


def said(one: dict[str, Any], korean: bool) -> list[str]:
    return lines_of_relations([one], lambda item: "tool-checked", korean=korean)


class CallsThatNoToolCouldTie(unittest.TestCase):
    def test_a_list_of_callers_counts_them(self) -> None:
        for links in ([(PAGE, "calls", FIND)], []):
            one = asked("who calls Orders.find", FIND, links, (LOST,))
            self.assertEqual(callers(one)["open"], {"total": 3, "places": ["shop:a.py:3"]})
            self.assertEqual(len([line for line in said(one, True) if "정하지 못한 곳이 3곳 있습니다. 더 있을 수 있습니다" in line]), 1)
            self.assertEqual(len([line for line in said(one, False) if "3 place(s) could not be decided, there may be more" in line]), 1)

    def test_those_of_another_source_and_those_that_were_settled_do_not_count(self) -> None:
        settled = {**LOST, "reason": "call-ambiguous", "waits": 1}
        more = ({**settled, "state": "filled"}, {**settled, "state": "none"})
        self.assertEqual(callers(asked("who calls Orders.find", FIND, [], (LOST, *more)))["open"]["total"], 1)
        self.assertNotIn("open", callers(asked("who calls Orders.find", FIND, [], ({**LOST, "waits": 2}, *more))))
        self.assertNotIn("open", callers(asked("who calls Orders.find", FIND, [], ({**LOST, "source": "web"},))))

    def test_what_it_calls_itself_and_who_calls_an_address_are_told_as_before(self) -> None:
        one = asked("what does Orders.find call", FIND, [(FIND, "calls", PAGE)], (LOST,))
        self.assertFalse(any("open" in group for group in one["groups"] if group["direction"] == "out"))
        self.assertNotIn("open", callers(asked("who calls shop/GET find", "route.shop/GET find", [], (LOST,))))


if __name__ == "__main__":
    unittest.main()
