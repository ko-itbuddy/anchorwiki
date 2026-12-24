"""`by-calls`: functions that call each other much are one group. All names are invented."""

from __future__ import annotations

import sys
import unittest
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.adapters.grouper.by_calls import ByCalls  # noqa: E402
from kagkit.domain.grouping import GroupEdge, GroupNode  # noqa: E402
from scripts._wiring import make_grouper  # noqa: E402
from tests.grouper_contract import GrouperContract  # noqa: E402


def fn(name: str) -> str:
    return f"fn.shop/app.py::{name}"


def nodes(*names: str) -> list[GroupNode]:
    return [GroupNode(fn(n), "function", n) for n in names]


def calls(*pairs: tuple[str, str]) -> list[GroupEdge]:
    return [GroupEdge(fn(a), "calls", fn(b)) for a, b in pairs]


ORDER = ("place_order", "check_stock", "add_line", "total")
MAIL = ("send_mail", "render", "address", "smtp")
NODES = nodes(*ORDER, *MAIL)
EDGES = calls(
    *(("place_order", n) for n in ORDER[1:]), ("check_stock", "add_line"), ("add_line", "total"),
    *(("send_mail", n) for n in MAIL[1:]), ("render", "address"), ("address", "smtp"),
    ("place_order", "send_mail"),  # the one call between the two parts
)


def members(found) -> list[set[str]]:
    return sorted((set(g.members) for g in found), key=sorted)


class TestByCalls(GrouperContract, unittest.TestCase):
    make = staticmethod(ByCalls)

    def test_one_call_between_two_parts_does_not_join_them(self) -> None:
        self.assertEqual(members(ByCalls().group(NODES, EDGES)), members_of(ORDER, MAIL))

    def test_the_most_connected_function_names_the_group(self) -> None:
        found = {g.key: g.label for g in ByCalls().group(NODES, EDGES)}
        self.assertEqual(found, {fn("place_order"): "place_order", fn("send_mail"): "send_mail"})

    def test_the_key_stays_when_the_code_changes(self) -> None:
        before = {g.key for g in ByCalls().group(NODES, EDGES)}
        more = [*NODES, *nodes("a_new_helper")]
        after = ByCalls().group(more, [*EDGES, *calls(("place_order", "a_new_helper"))])
        self.assertEqual({g.key for g in after}, before)
        self.assertIn(fn("a_new_helper"), next(g.members for g in after if g.key == fn("place_order")))

    def test_a_function_without_calls_is_in_no_group(self) -> None:
        found = ByCalls().group([*NODES, *nodes("alone")], [*EDGES, *calls(("alone", "alone"))])
        self.assertNotIn(fn("alone"), {m for g in found for m in g.members})

    def test_only_calls_count(self) -> None:
        other = [GroupEdge(e.src, "contains", e.dst) for e in EDGES]
        self.assertEqual(ByCalls().group(NODES, other), [])

    def test_direction_and_repeats_change_nothing(self) -> None:
        turned = [GroupEdge(e.dst, e.rel, e.src) for e in EDGES]
        self.assertEqual(ByCalls().group(NODES, [*EDGES, *turned]), ByCalls().group(NODES, EDGES))

    def test_many_small_parts_in_one_chain_stay_apart(self) -> None:
        # Needs the second level: parts that are merged must still be judged by the whole graph.
        parts = [[f"p{i}_{j}" for j in range(5)] for i in range(6)]
        edges = calls(*(pair for part in parts for pair in combinations(part, 2)))
        edges += calls(*((a[0], b[1]) for a, b in zip(parts, parts[1:])))
        found = ByCalls().group(nodes(*(n for part in parts for n in part)), edges)
        self.assertEqual(members(found), members_of(*parts))

    def test_it_can_be_chosen_by_name(self) -> None:
        self.assertIsInstance(make_grouper("by-calls"), ByCalls)


def members_of(*parts) -> list[set[str]]:
    return sorted(({fn(n) for n in part} for part in parts), key=sorted)


if __name__ == "__main__":
    unittest.main()
