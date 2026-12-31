"""Regression tests for upstream relation answers using an in-memory graph."""

import unittest
from collections.abc import Collection
from typing import Any, cast

import tests  # noqa: F401

from gungye_wiki.application.entry_points_uc import relation_layers
from gungye_wiki.domain.entry_points import path_grade, seed_kinds, upstream
from gungye_wiki.domain.filters import Where
from gungye_wiki.domain.model import canonical_json
from gungye_wiki.domain.node_id import new_id
from gungye_wiki.ports.protocols import KnowledgeStore


def edge(src: str, rel: str, dst: str, confidence: str = "tool-checked") -> dict[str, Any]:
    return {"src": src, "rel": rel, "dst": dst, "confidence": confidence}


class Graph:
    def __init__(self, rows: list[dict[str, Any]], nodes: dict[str, dict[str, str]] | None = None) -> None:
        self.rows = rows
        self.nodes = nodes or {}

    def edges_of(self, nodes: list[str], rel: Collection[str] | None = None, direction: str = "both") -> list[dict[str, Any]]:
        return [e for e in self.rows if (rel is None or e["rel"] in rel)
                and (direction != "out" and e["dst"] in nodes or direction != "in" and e["src"] in nodes)]

    def neighbours(self, nodes: list[str], depth: int) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
        rows = [
            self.nodes.get(n, {"id": n, "type": {"api": "route", "screen": "screen"}.get(n, "function"), "label": n})
            for n in nodes
        ]
        return rows, []

    def evidence_of(self, keys: Collection[str]) -> dict[str, list[dict[str, str]]]:
        return {key: [{"source": "shop", "locator_json": '{"path":"orders.py","line_start":4}'}] for key in keys}

    def matching(self, where: Where) -> set[str]:
        return {"gap"}


class TestEntryPoints(unittest.TestCase):
    def test_writer_path_reaches_screen_and_never_crosses_another_table(self) -> None:
        graph = Graph([
            edge("writer", "updates", "orders"), edge("ReportService", "reads", "orders"),
            edge("writer", "writes", "other"), edge("unrelated", "reads", "other"),
            edge("api", "routes", "writer"), edge("screen", "requests", "api", "heuristic"),
            edge("longer", "calls", "api"), edge("screen", "calls", "longer"),
        ])
        walk = upstream({"orders": seed_kinds(["writes"])}, graph.edges_of(["orders"]), graph.edges_of)
        self.assertEqual(set(walk.paths), {"orders", "writer", "api", "longer", "screen"})
        self.assertEqual([hop.end for hop in walk.paths["screen"]], ["writer", "api", "screen"])
        self.assertEqual(path_grade(walk.paths["screen"]), "heuristic")
        layers, _, _ = relation_layers(cast(KnowledgeStore, graph), [
            {"id": "orders", "asked_incoming": ["writes"]},
        ], 200)
        self.assertEqual(layers["summary"], {"direct": 2, "apis": 1, "screens": 1, "unknowns": 1})
        self.assertEqual(layers["open_gaps"], [{"source": "shop", "place": "orders.py:4"}])

    def test_caller_question_uses_all_incoming_kinds_and_finds_a_screen_module(self) -> None:
        module = new_id("module", "shop", "Orders.tsx")
        save = new_id("function", "shop", "Orders.tsx", "save")
        retry = new_id("function", "shop", "Orders.tsx", "retry")
        graph = Graph(
            [edge(save, "requests", "api"), edge(retry, "requests", "api"), edge("proxy", "delegates", "api")],
            {
                module: {"id": module, "type": "module", "label": "Orders.tsx",
                         "attrs_json": canonical_json({"titles": canonical_json(["Orders"])})},
                "proxy": {"id": "proxy", "type": "route", "label": "Proxy API"},
            },
        )
        layers, _, _ = relation_layers(cast(KnowledgeStore, graph), [{"id": "api", "asked_incoming": ["calls"]}], 200)
        self.assertEqual(layers["summary"]["screens"], 1)
        self.assertEqual({entry["id"] for entry in layers["entry_points"]}, {module, "proxy"})

    def test_step_cap_identifies_frontier_with_more_hops(self) -> None:
        graph = Graph([edge("a", "calls", "target"), edge("b", "calls", "a"), edge("c", "calls", "b")])
        direct = graph.edges_of(["target"])
        self.assertEqual(upstream({"target": None}, direct, graph.edges_of, step_cap=2).stopped, ["b"])
        self.assertEqual(upstream({"target": None}, direct, graph.edges_of, step_cap=3).stopped, [])

    def test_direct_count_spans_same_name_targets_and_exceeds_budget(self) -> None:
        targets = ["one.orders", "two.orders"]
        graph = Graph([edge(f"writer{i}", "writes", target) for i in range(36) for target in targets])
        layers, direct, used = relation_layers(cast(KnowledgeStore, graph), [{"id": target, "groups": []} for target in targets], 60)
        self.assertEqual((layers["summary"]["direct"], len(direct), used), (72, 72, 72))
        self.assertEqual(layers["direct_by_kind"], {"writes": 72})
