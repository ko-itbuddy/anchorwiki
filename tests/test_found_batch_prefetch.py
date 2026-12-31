"""Regression tests ensuring Found lookups are batch-prefetched via SQLite FindingsStore IN queries."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.findings_store import FindingsStore  # noqa: E402
from gungye_wiki.application.blocked_uc import _Links  # noqa: E402
from gungye_wiki.application.findings import Found  # noqa: E402
from gungye_wiki.application.look_uc import _further, starts_of  # noqa: E402
from gungye_wiki.application.parts_uc import _fact  # noqa: E402
from gungye_wiki.application.relations_uc import RelationLines, edge_key  # noqa: E402
from gungye_wiki.domain.pack_merge import merge_packs  # noqa: E402

_LOADER = TomlPackLoader()
_JIRA_PACK = _LOADER.load(str(ROOT / "packs" / "jira-tickets"))
_CODE_PACK = merge_packs([_LOADER.load(str(ROOT / "packs" / "code-repo"))], _LOADER.catalogue())


class _CountingFindingsStore(FindingsStore):
    """Real SQLite FindingsStore executing Peewee IN (SELECT value FROM json_each(?)) queries."""

    def __init__(self, path: str) -> None:
        super().__init__(path)
        self.calls: list[tuple[str, int]] = []

    def findings(self, kind: str, keys: Any = None) -> dict[str, Any]:
        asked = set(keys) if keys is not None else None
        self.calls.append((kind, len(asked) if asked is not None else -1))
        return super().findings(kind, asked)

    def count_kind(self, kind: str) -> int:
        return sum(1 for k, _ in self.calls if k == kind)

    def close(self) -> None:
        if self._read is not None:
            self._read[1].close()
            self._read = None


class _StubStore:
    def __init__(self, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> None:
        self._nodes = nodes
        self._edges = edges
        self.evidence_calls: list[int] = []

    def neighbours(
        self, ids: list[str], rel: Any = None, direction: str = "both", depth: int = 1,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        near = set(ids)
        want = None if rel is None else ({rel} if isinstance(rel, str) else set(rel))
        edges = [
            e for e in self._edges
            if (want is None or e["rel"] in want)
            and ((e["src"] in near and direction != "in") or (e["dst"] in near and direction != "out"))
        ]
        if direction == "both" and not near:
            return [], []
        ends = near | {str(e["src"]) for e in edges} | {str(e["dst"]) for e in edges}
        return [n for n in self._nodes if n["id"] in ends], edges

    def edges_of(
        self, ids: list[str], rel: Any = None, direction: str = "both", depth: int = 1,
    ) -> list[dict[str, Any]]:
        return self.neighbours(ids, rel=rel, direction=direction, depth=depth)[1]

    def evidence_of(self, keys: list[str]) -> dict[str, list[dict[str, Any]]]:
        self.evidence_calls.append(len(keys))
        return {k: [] for k in keys}

    def evidence(self, key: str) -> list[dict[str, Any]]:
        self.evidence_calls.append(1)
        return []


class TestFoundBatchPrefetch(unittest.TestCase):
    def _make_store(self, rows: list[tuple[str, str, Any]] = ()) -> _CountingFindingsStore:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = _CountingFindingsStore(str(Path(tmp.name) / "findings.db"))
        self.addCleanup(store.close)
        store.write_findings(rows)
        return store

    def test_blocked_order_prefetches_refuted_and_stale_once(self) -> None:
        n = 20
        nodes = [{"id": f"t{i}", "type": "ticket", "label": f"T-{i}", "attrs_json": "{}"} for i in range(n + 1)]
        edges = [{"src": "t0", "rel": "blocks", "dst": f"t{i}", "confidence": "heuristic"} for i in range(1, n + 1)]
        shown_edges = [e for e in edges if e["dst"] != "t2"]
        full = _StubStore(nodes, edges)
        shown = _StubStore(nodes, shown_edges)
        findings = self._make_store([
            ("refuted", edge_key(edges[0]), True),
            ("stale", edge_key(edges[1]), [{"status": "stale"}]),
        ])
        order = _Links(shown, full, _JIRA_PACK, Found(findings, "refuted"), Found(findings, "stale"))  # type: ignore[arg-type]
        _before, after, unsure = order.of("t0")
        self.assertEqual(findings.count_kind("refuted"), 1)
        self.assertEqual(findings.count_kind("stale"), 1)
        self.assertNotIn("t1", after)
        self.assertNotIn("t2", after)
        self.assertIn("t3", after)
        self.assertEqual(unsure, 0)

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
        shown = [e for e in edges if e["dst"] != "t2"]
        store = _StubStore(list(nodes.values()), edges)
        findings = self._make_store([
            ("stale", edge_key(edges[1]), [{"status": "changed"}]),
            ("person", edge_key(edges[2]), True),
            ("decision", "t1", {"state": "accepted", "problem": ""}),
        ])
        view = SimpleNamespace(
            full=store,
            newer=Found(findings, "superseded"),
            stale=Found(findings, "stale"),
            refuted=Found(findings, "refuted"),
            by_person=Found(findings, "person"),
            decisions=Found(findings, "decision"),
            addresses=[],
        )
        lines = RelationLines(view, _JIRA_PACK, nodes, shown, edges, {}, lambda keys: {})  # type: ignore[arg-type]
        items = [lines.item(lines.known[edge_key(edge)], str(edge["dst"])) for edge in edges]
        for kind in ("superseded", "stale", "refuted", "person", "decision"):
            self.assertEqual(findings.count_kind(kind), 1, f"{kind} calls: {findings.calls}")
        self.assertEqual(len(store.evidence_calls), 1, store.evidence_calls)
        self.assertEqual(items[1]["status"], "changed")

    def test_parts_and_split_batch_read_pattern(self) -> None:
        n = 20
        nodes = [
            {"id": f"n{i}", "type": "ticket", "label": f"N-{i}", "summary": "", "confidence": "heuristic"}
            for i in range(n)
        ]
        findings = self._make_store([
            ("decision", "n0", {"state": "accepted", "problem": ""}),
            ("stale", "node:n1", [{"status": "stale"}]),
        ])
        view = SimpleNamespace(decisions=Found(findings, "decision"), stale=Found(findings, "stale"))
        view.decisions.read(node["id"] for node in nodes)
        facts = [_fact(node, view) for node in nodes]  # type: ignore[arg-type]
        self.assertEqual(findings.count_kind("decision"), 1)
        self.assertIn("state: accepted", facts[0].about)

        ids = [node["id"] for node in nodes]
        view.stale.read(f"node:{old}" for old in ids)
        statuses = {old: str(entries[0]["status"]) for old in ids if (entries := view.stale.get(f"node:{old}"))}
        self.assertEqual(findings.count_kind("stale"), 1)
        self.assertEqual(statuses, {"n1": "stale"})

    def test_starts_of_prefetches_refuted_in_one_batch_per_ring(self) -> None:
        nodes = [
            {"id": "column.orders_state", "type": "column", "label": "orders_state", "confidence": "heuristic"},
            {"id": "table.orders", "type": "table", "label": "orders", "confidence": "heuristic"},
            {"id": "table.orders_old", "type": "table", "label": "orders_old", "confidence": "heuristic"},
            {"id": "module.shop", "type": "module", "label": "shop", "confidence": "heuristic"},
            *[
                {"id": f"function.f{i}", "type": "function", "label": f"f{i}", "confidence": "heuristic"}
                for i in range(10)
            ],
        ]
        col_edges = [
            {"src": "table.orders", "rel": "has", "dst": "column.orders_state", "confidence": "tool-checked", "origin": "extract"},
            {"src": "table.orders_old", "rel": "has", "dst": "column.orders_state", "confidence": "tool-checked", "origin": "extract"},
        ]
        mod_edges = [
            {"src": "module.shop", "rel": "contains", "dst": f"function.f{i}", "confidence": "tool-checked", "origin": "extract"}
            for i in range(10)
        ]
        store = _StubStore(nodes, [*col_edges, *mod_edges])

        col_findings = self._make_store([("refuted", edge_key(col_edges[1]), True)])
        col_view = SimpleNamespace(refuted=Found(col_findings, "refuted"))
        tables = starts_of(col_view, store, _CODE_PACK, nodes[0])  # type: ignore[arg-type]
        self.assertEqual(tables, {"table.orders": "whole"})
        self.assertEqual(col_findings.count_kind("refuted"), 1, col_findings.calls)

        mod_findings = self._make_store([("refuted", edge_key(mod_edges[0]), True)])
        mod_view = SimpleNamespace(refuted=Found(mod_findings, "refuted"))
        parts = starts_of(mod_view, store, _CODE_PACK, nodes[3])  # type: ignore[arg-type]
        self.assertNotIn("function.f0", parts)
        self.assertEqual(len(parts), 9)
        self.assertEqual(mod_findings.count_kind("refuted"), 1, mod_findings.calls)

    def test_further_prefetches_here_and_away_edges_in_one_batch(self) -> None:
        nodes = [
            {"id": "function.close_order", "type": "function", "label": "close_order", "confidence": "heuristic"},
            {"id": "function.nightly", "type": "function", "label": "nightly", "confidence": "heuristic"},
            {"id": "function.stale_caller", "type": "function", "label": "stale_caller", "confidence": "heuristic"},
            {"id": "function.bad_caller", "type": "function", "label": "bad_caller", "confidence": "heuristic"},
        ]
        here_edge = {"src": "function.nightly", "rel": "calls", "dst": "function.close_order", "confidence": "tool-checked", "origin": "extract"}
        stale_edge = {"src": "function.stale_caller", "rel": "calls", "dst": "function.close_order", "confidence": "tool-checked", "origin": "extract"}
        bad_edge = {"src": "function.bad_caller", "rel": "calls", "dst": "function.close_order", "confidence": "tool-checked", "origin": "extract"}
        full = _StubStore(nodes, [here_edge, stale_edge, bad_edge])
        shown = _StubStore(nodes, [here_edge])
        findings = self._make_store([
            ("refuted", edge_key(bad_edge), True),
            ("stale", edge_key(stale_edge), [{"status": "changed"}]),
        ])
        view = SimpleNamespace(
            full=full,
            newer=Found(findings, "superseded"),
            stale=Found(findings, "stale"),
            refuted=Found(findings, "refuted"),
            by_person=Found(findings, "person"),
            decisions=Found(findings, "decision"),
            addresses=[],
        )
        listed = [{
            "groups": [{
                "items": [{"id": "function.close_order", "look": True, "confidence": "heuristic"}],
            }],
        }]
        outcome = SimpleNamespace(bundle={}, several={})
        result = _further(view, shown, _CODE_PACK, listed, {"table.orders"}, outcome, lambda keys: {})  # type: ignore[arg-type]
        self.assertEqual(findings.count_kind("refuted"), 1, findings.calls)
        self.assertEqual(findings.count_kind("stale"), 1, findings.calls)
        self.assertEqual(len(result["further"]), 1)
        group = result["further"][0]
        self.assertEqual((group["total"], group["holds"], group["changed"]), (2, 1, 1))
        shown_ids = [item["id"] for item in group["items"]]
        self.assertEqual(shown_ids, ["function.nightly"])


if __name__ == "__main__":
    unittest.main()
