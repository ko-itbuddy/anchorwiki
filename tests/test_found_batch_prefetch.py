"""Regression tests ensuring Found lookups are batch-prefetched instead of queried one by one."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.application.blocked_uc import _Links  # noqa: E402
from kagkit.application.findings import Found  # noqa: E402
from kagkit.application.parts_uc import _fact  # noqa: E402
from kagkit.application.relations_uc import RelationLines, edge_key  # noqa: E402
from kagkit.domain.row_hash import format_row_key  # noqa: E402

_JIRA_PACK = TomlPackLoader().load(str(ROOT / "packs" / "jira-tickets"))


class _CountingFindings:
    def __init__(self, data: dict[str, dict[str, Any]] | None = None) -> None:
        self.data = data or {}
        self.calls: list[tuple[str, int]] = []

    def write_findings(self, found: Any) -> None:
        pass

    def findings(self, kind: str, keys: Any = None) -> dict[str, Any]:
        asked = set(keys) if keys is not None else None
        self.calls.append((kind, len(asked) if asked is not None else -1))
        bucket = self.data.get(kind, {})
        if asked is None:
            return dict(bucket)
        return {k: v for k, v in bucket.items() if k in asked}

    def count_kind(self, kind: str) -> int:
        return sum(1 for k, _ in self.calls if k == kind)


class _StubStore:
    def __init__(self, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> None:
        self._nodes = nodes
        self._edges = edges
        self.evidence_calls: list[int] = []

    def neighbours(self, ids: list[str], depth: int = 1) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        return list(self._nodes), list(self._edges)

    def evidence_of(self, keys: list[str]) -> dict[str, list[dict[str, Any]]]:
        self.evidence_calls.append(len(keys))
        return {k: [] for k in keys}

    def evidence(self, key: str) -> list[dict[str, Any]]:
        self.evidence_calls.append(1)
        return []


class TestFoundBatchPrefetch(unittest.TestCase):
    def test_blocked_order_prefetches_refuted_and_stale_once(self) -> None:
        n = 20
        nodes = [{"id": f"t{i}", "type": "ticket", "label": f"T-{i}", "attrs_json": "{}"} for i in range(n + 1)]
        edges = [{"src": "t0", "rel": "blocks", "dst": f"t{i}", "confidence": "heuristic"} for i in range(1, n + 1)]
        store = _StubStore(nodes, edges)
        counter = _CountingFindings()
        order = _Links(store, store, _JIRA_PACK, Found(counter, "refuted"), Found(counter, "stale"))  # type: ignore[arg-type]
        order.of("t0")
        self.assertEqual(counter.count_kind("refuted"), 1)
        self.assertEqual(counter.count_kind("stale"), 1)

    def test_relation_lines_prefetches_all_findings_and_evidence_once(self) -> None:
        n = 20
        nodes = {
            f"t{i}": {"id": f"t{i}", "type": "ticket", "label": f"T-{i}", "confidence": "heuristic"}
            for i in range(n + 1)
        }
        edges = [
            {"src": "t0", "rel": "blocks", "dst": f"t{i}", "confidence": "heuristic", "origin": "extract"}
            for i in range(1, n + 1)
        ]
        store = _StubStore(list(nodes.values()), edges)
        counter = _CountingFindings()
        view = SimpleNamespace(
            full=store,
            newer=Found(counter, "newer"),
            stale=Found(counter, "stale"),
            refuted=Found(counter, "refuted"),
            by_person=Found(counter, "person"),
            decisions=Found(counter, "decision"),
            addresses=[],
        )
        lines = RelationLines(view, _JIRA_PACK, nodes, edges, edges, {}, lambda keys: {})  # type: ignore[arg-type]
        for edge in edges:
            lines.item(lines.known[edge_key(edge)], str(edge["dst"]))
        for kind in ("newer", "stale", "refuted", "person", "decision"):
            self.assertEqual(counter.count_kind(kind), 1, f"{kind} calls: {counter.calls}")
        self.assertEqual(len(store.evidence_calls), 1, store.evidence_calls)

    def test_parts_and_split_batch_read_pattern(self) -> None:
        n = 20
        nodes = [
            {"id": f"n{i}", "type": "ticket", "label": f"N-{i}", "summary": "", "confidence": "heuristic"}
            for i in range(n)
        ]
        counter = _CountingFindings()
        view = SimpleNamespace(decisions=Found(counter, "decision"), stale=Found(counter, "stale"))
        view.decisions.read(node["id"] for node in nodes)
        for node in nodes:
            _fact(node, view)  # type: ignore[arg-type]
        self.assertEqual(counter.count_kind("decision"), 1)

        ids = [node["id"] for node in nodes]
        view.stale.read(f"node:{old}" for old in ids)
        _ = {old: str(entries[0]["status"]) for old in ids if (entries := view.stale.get(f"node:{old}"))}
        self.assertEqual(counter.count_kind("stale"), 1)


if __name__ == "__main__":
    unittest.main()
