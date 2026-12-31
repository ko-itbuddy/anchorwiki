"""What may break when a thing is removed, however many steps away: the walk alone, without a store."""

from __future__ import annotations

import unittest
from collections.abc import Sequence

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.domain.reach import LIMIT_HIT, Link, Reach, Thing, what_breaks
from tests.test_look_before_a_change import PACK

Told = tuple[str, str, str]
TYPES = {"T": "table", "R": "route", "Q": "queue", "S": "schedule", "M": "module", "C": "column", "P": "section", "V": "screen"}

SHOP: list[Told] = [
    ("save_impl", "updates", "T.orders"), ("save_impl", "overrides", "save_iface"), ("other_impl", "overrides", "save_iface"),
    ("other_caller", "calls", "other_impl"), ("close", "calls", "save_iface"), ("R.close", "routes", "close"), ("client", "requests", "R.close"),
    ("page", "uses_component", "client"), ("nightly", "calls", "close"), ("nightly", "runs_at", "S.two"), ("weekly", "runs_at", "S.two"),
    ("close", "publishes", "Q.paid"), ("on_paid", "consumes", "Q.paid"), ("M.m2", "contains", "close"),
]


def thing(one: str) -> Thing:
    return Thing(one, TYPES.get(one.partition(".")[0], "function"), one)


class Near:
    """The relations of a ring, as a store gives them; `said`: relation -> its confidence and why it does not hold."""

    def __init__(self, told: Sequence[Told], said: dict[Told, tuple[str, str]] | None = None) -> None:
        self.links = [Link(*one, *(said or {}).get(one, ("tool-checked", ""))) for one in told]
        self.asked: list[list[str]] = []

    def __call__(self, ring: Sequence[str]) -> tuple[list[Thing], list[Link]]:
        self.asked.append(list(ring))
        links = [link for link in self.links if {link.src, link.dst} & {*ring}]
        return [thing(one) for one in sorted({*ring, *(end for link in links for end in (link.src, link.dst))})], links


def walk(start: str, told: Sequence[Told] = SHOP, said: dict[Told, tuple[str, str]] | None = None, **more: int) -> Reach:
    return what_breaks(PACK, start.split(), Near(told, said), **more)


def ends(found: Reach) -> dict[str, int]:
    return {end.id: end.steps for end in found.ends}


class Walk(unittest.TestCase):
    def test_it_goes_on_to_the_last_step(self) -> None:
        found = walk("T.orders")
        self.assertEqual({one: thing.steps for one, thing in found.things.items() if thing.steps},
                         {"save_impl": 1, "save_iface": 2, "close": 3, "R.close": 4, "nightly": 4, "Q.paid": 4, "client": 5, "S.two": 5, "on_paid": 5, "page": 6})
        self.assertEqual(ends(found), {"R.close": 4, "Q.paid": 4, "S.two": 5, "on_paid": 5, "page": 6})
        self.assertEqual(found.farthest, 6)
        self.assertEqual(found.counts, {"door": 1, "queue": 1, "clock": 1, "view": 0})
        self.assertEqual(found.between, {"function": 5})
        self.assertEqual(found.short, ())

    def test_each_end_has_the_chain_that_leads_to_it(self) -> None:
        end = next(end for end in walk("T.orders").ends if end.id == "S.two")
        self.assertEqual([(link.src, link.rel, link.dst) for link in end.chain], [
            ("save_impl", "updates", "T.orders"), ("save_impl", "overrides", "save_iface"), ("close", "calls", "save_iface"), ("nightly", "calls", "close"),
            ("nightly", "runs_at", "S.two")])

    def test_who_calls_the_interface_is_reached_and_its_other_implementation_is_not(self) -> None:
        self.assertFalse({"other_impl", "other_caller", "weekly"} & walk("T.orders").things.keys())
        self.assertLessEqual({"other_impl", "other_caller", "close"}, walk("save_iface").things.keys())

    def test_an_interface_that_is_reached_as_itself_later_has_all_its_implementations(self) -> None:
        told = [*SHOP, ("step", "reads", "T.orders"), ("step_2", "calls", "step"), ("save_iface", "calls", "step_2")]
        found = walk("T.orders", told)
        self.assertEqual((found.things["save_iface"].steps, found.things["other_impl"].steps), (2, 4))

    def test_two_that_draw_one_screen_do_not_break_each_other(self) -> None:
        told = [("draw_a", "draws", "V.cart"), ("draw_b", "draws", "V.cart"), ("draw_a", "calls", "sum")]
        self.assertEqual(walk("sum", told).things.keys(), {"sum", "draw_a", "V.cart"})
        self.assertEqual(walk("V.cart", told).things.keys(), {"V.cart", "draw_a", "draw_b"})

    def test_a_circle_ends_and_is_one_entry(self) -> None:
        told = [("a", "calls", "x"), ("b", "calls", "a"), ("c", "calls", "b"), ("a", "calls", "c"), ("alone", "calls", "alone"), ("alone", "calls", "x")]
        found = walk("x", told)
        self.assertEqual([(end.id, end.circle) for end in found.ends], [("a", ("b", "c")), ("alone", ())])
        self.assertEqual(found.between, {})  # the members of a circle are named with it
        self.assertEqual([(end.id, end.circle) for end in walk("x", [*told, ("top", "calls", "c")]).ends], [("alone", ()), ("top", ())])

    def test_of_two_circles_behind_one_another_the_last_is_the_end(self) -> None:
        told = [("a", "calls", "x"), ("b", "calls", "a"), ("a", "calls", "b"), ("c", "calls", "b"), ("d", "calls", "c"), ("c", "calls", "d")]
        self.assertEqual([(end.id, end.circle) for end in walk("x", told).ends], [("c", ("d",))])

    def test_what_leads_back_to_the_start_only_is_an_end(self) -> None:
        self.assertEqual(ends(walk("x y", [("a", "calls", "x"), ("y", "calls", "a"), ("x", "calls", "y")])), {"a": 1})

    def test_a_refuted_relation_is_not_walked_and_a_changed_one_is_marked(self) -> None:
        told = [("a", "calls", "x"), ("b", "calls", "a"), ("no", "calls", "x"), ("behind_no", "calls", "no")]
        found = walk("x", told, {told[2]: ("heuristic", "refuted"), told[0]: ("tool-checked", "changed")})
        self.assertEqual(ends(found), {"b": 2})
        self.assertEqual([link.why for link in found.ends[0].chain], ["changed", ""])

    def test_a_chain_is_as_sure_as_its_weakest_step_and_the_surer_of_two_is_kept(self) -> None:
        told = [("a", "calls", "x"), ("z", "calls", "x"), ("top", "calls", "a"), ("top", "calls", "z")]
        self.assertEqual(walk("x", told).ends[0].grade, "tool-checked")
        found = walk("x", told, {told[0]: ("heuristic", "")})
        self.assertEqual(([link.src for link in found.ends[0].chain], found.ends[0].grade), (["z", "top"], "tool-checked"))
        found = walk("x", told, {told[0]: ("heuristic", ""), told[1]: ("heuristic", "")})
        self.assertEqual(found.ends[0].grade, "heuristic")

    def test_imports_are_followed_once(self) -> None:
        self.assertEqual(ends(walk("M.a", [("M.b", "imports", "M.a"), ("M.c", "imports", "M.b")])), {"M.b": 1})

    def test_tickets_rules_and_pages_are_no_part_of_it(self) -> None:
        told = [("P.how", "references", "T.orders"), ("P.more", "references", "P.how"), ("T.orders", "has", "C.day"), ("C.other", "references", "C.day")]
        self.assertEqual(ends(walk("T.orders", told)), {})
        self.assertEqual(ends(walk("C.day", told)), {"C.other": 1})  # a foreign key

    def test_the_limit_is_said_and_what_was_not_followed_is_no_end(self) -> None:
        told = [(f"f{n + 1}", "calls", f"f{n}") for n in range(9)] + [("side", "calls", "f0")]
        found = walk("f0", told, limit=4)
        self.assertEqual([(short.reason, short.total) for short in found.short], [(LIMIT_HIT, 4)])
        self.assertEqual((len(found.things) - 1, ends(found)), (4, {"side": 1}))
        self.assertEqual(walk("f0", told, limit=10).short, ())

    def test_one_reading_for_each_step(self) -> None:
        near = Near(SHOP)
        what_breaks(PACK, ["T.orders"], near)
        self.assertEqual([len(ring) for ring in near.asked], [1, 1, 1, 1, 3, 3, 1])

    def test_a_relation_that_no_catalogue_gives_a_direction_is_not_walked(self) -> None:
        self.assertEqual(walk("x", [("a", "never_heard_of", "x")]).ends, ())


if __name__ == "__main__":
    unittest.main()
