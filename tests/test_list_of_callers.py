"""A list of callers says what it does not hold: calls that no tool could tie, callers of the method that this one implements,
and uses as a value."""

from __future__ import annotations

import unittest
from typing import Any

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.application.open_ends_uc import add_open_ends
from gungye_wiki.domain.relations import lines_of_relations
from tests.test_how_far_it_looked import Wiki
from tests.test_look_before_a_change import PACK, ask

JAVA = "function.shop/a.java::"
FIND, IMPL, OTHER = f"{JAVA}Orders.find", f"{JAVA}OrdersImpl.find", f"{JAVA}OrdersMock.find"
PAGE, LISTENER = f"{JAVA}Page.show", f"{JAVA}Listener.on"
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


class UsesAsAValue(unittest.TestCase):
    def test_a_list_of_callers_says_on_one_line_that_it_does_not_count_them(self) -> None:
        for links in ([(PAGE, "calls", FIND)], []):
            one = asked("who calls Orders.find", FIND, links)
            self.assertEqual(callers(one)["not_counted"], "uses as a value")
            self.assertEqual(sum("값으로 넘긴 곳" in line for line in said(one, True)), 1)
            self.assertEqual(sum("hands it over as a value" in line for line in said(one, False)), 1)

    def test_only_the_callers_of_code_have_it(self) -> None:
        for one in (asked("what does Orders.find call", FIND, [(FIND, "calls", PAGE)]), asked("who calls shop/GET find", "route.shop/GET find", [])):
            self.assertFalse(any("not_counted" in group for group in one["groups"]))


class CallersOfTheMethodAbove(unittest.TestCase):
    LINKS = [(PAGE, "calls", FIND), (LISTENER, "calls", FIND), (IMPL, "overrides", FIND), (OTHER, "overrides", FIND)]

    def test_who_calls_an_implementation_through_what_it_implements_is_named_on_one_line(self) -> None:
        one = asked("who calls OrdersImpl.find", IMPL, self.LINKS)
        self.assertEqual(callers(one)["above"], {"of": [FIND], "total": 2, "items": [LISTENER, PAGE]})
        for korean, words in ((True, "실행할 때 이것으로 이어질"), (False, "which this implements")):
            line, = [line for line in said(one, korean) if words in line]
            for name in (FIND, PAGE, LISTENER):
                self.assertIn(name, line)

    def test_only_those_that_the_list_does_not_have_already(self) -> None:
        one = asked("who calls OrdersImpl.find", IMPL, [*self.LINKS, (PAGE, "calls", IMPL), (IMPL, "calls", FIND)])
        self.assertEqual(callers(one)["above"]["items"], [LISTENER])

    def test_through_an_interface_of_an_interface(self) -> None:
        base = f"{JAVA}Base.find"
        one = asked("who calls OrdersImpl.find", IMPL, [(IMPL, "overrides", FIND), (FIND, "overrides", base), (PAGE, "calls", base), (base, "overrides", IMPL)])
        self.assertEqual(callers(one)["above"], {"of": [FIND, base], "total": 1, "items": [PAGE]})

    def test_nothing_is_said_where_there_is_none(self) -> None:
        self.assertNotIn("above", callers(asked("who calls Orders.find", FIND, self.LINKS)))
        self.assertNotIn("above", callers(asked("who calls OrdersImpl.find", IMPL, [(IMPL, "overrides", FIND)])))


if __name__ == "__main__":
    unittest.main()
