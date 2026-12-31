"""The contract of the `Grouper` port. A test class of an adapter takes `GrouperContract` as its first
base class, before `unittest.TestCase`, and sets `make`."""

from __future__ import annotations

import random
from typing import Any

from gungye_wiki.domain.grouping import GroupEdge, GroupNode, broken_rules

# Two parts without a relation between them, a node alone, a cycle, a relation to itself and a double one.
NODES = [GroupNode(f"fn.app/{p}.py::{n}", "function", n) for p in ("orders", "users") for n in ("read", "write", "check", "환불")]
NODES += [GroupNode("table.db/shop/orders", "table", "orders"), GroupNode("mod.app/alone.py", "module", "alone")]
_O, _U = [n.id for n in NODES[:4]], [n.id for n in NODES[4:8]]
EDGES = [GroupEdge(a, "calls", b) for part in (_O, _U) for a, b in zip(part, part[1:] + part[:1])]
EDGES += [GroupEdge(_O[0], "calls", _O[0]), GroupEdge(_O[0], "reads", NODES[8].id), GroupEdge(_O[0], "writes", NODES[8].id)]


class GrouperContract:
    make: Any = None  # a callable that returns a new adapter: `make = staticmethod(MyGrouper)`

    def shape(self, groups: Any) -> list[tuple[str, str, frozenset[str]]]:
        return sorted((key, label, frozenset(members)) for key, label, members in groups)

    def test_it_says_who_it_is(self: Any) -> None:
        grouper = self.make()
        self.assertTrue(grouper.name.strip() and grouper.version.strip())

    def test_results_can_be_stored(self: Any) -> None:
        for nodes, edges in ((NODES, EDGES), (NODES, []), (NODES[:1], []), ([], [])):
            with self.subTest(nodes=len(nodes), edges=len(edges)):
                self.assertEqual(broken_rules(nodes, self.make().group(nodes, edges)), [])

    def test_the_order_of_the_input_changes_nothing(self: Any) -> None:
        first = self.shape(self.make().group(NODES, EDGES))
        for seed in range(5):
            nodes, edges = list(NODES), list(EDGES)
            random.Random(seed).shuffle(nodes)
            random.Random(seed).shuffle(edges)
            self.assertEqual(self.shape(self.make().group(nodes, edges)), first)

    def test_a_second_call_gives_the_same_and_the_input_stays(self: Any) -> None:
        grouper, nodes, edges = self.make(), list(NODES), list(EDGES)
        first = self.shape(grouper.group(nodes, edges))
        self.assertEqual(self.shape(grouper.group(nodes, edges)), first)
        self.assertEqual((nodes, edges), (NODES, EDGES))
