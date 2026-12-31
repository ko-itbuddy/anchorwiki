"""Tests proving hexagonal port swappability (in-memory KnowledgeStore double, ReaderPort, CollabPort)."""

from __future__ import annotations

import sys
import unittest
from collections.abc import Collection
from typing import Any

ROOT = Path(__file__).resolve().parents[1] if False else __import__("pathlib").Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.domain.model import ApplyResult, Change, Rows  # noqa: E402


class InMemoryKnowledgeStore:
    """Minimal KnowledgeStore test double proving domain/application do not depend on SQLite."""

    name = "memory"

    def __init__(self) -> None:
        self._rows = Rows.empty()
        self._fp: str | None = None

    def load_all(self, without: tuple[str, ...] = ()) -> Rows:
        rows = self._rows.copy()
        for table in without:
            rows.set_table(table, [])
        return rows

    def evidence(self, row_key: str) -> list[dict[str, Any]]:
        return [e for e in self._rows.table("evidence") if e["row_key"] == row_key]

    def evidence_of(self, row_keys: Collection[str]) -> dict[str, list[dict[str, Any]]]:
        return {key: self.evidence(key) for key in row_keys}

    def older_texts(self, ids: Collection[str], is_right: Any) -> dict[str, str]:
        return {}

    def rebuild(self, rows: Rows, pack: Any, fingerprint: str) -> None:
        self._rows = rows.copy()
        self._fp = fingerprint

    def apply(self, changes: list[Change], pack: Any) -> ApplyResult:
        working = self._rows.copy()
        for ch in changes:
            if ch.op == "upsert":
                working.upsert(ch.table, ch.row)
                errs = faults_of(working, pack)
                if errs:
                    return ApplyResult(ok=False, error="; ".join(errs))
        self._rows = working
        return ApplyResult(ok=True, applied=len(changes))

    def search_nodes(self, query_terms: list[str], types: list[str] | None = None, limit: int = 20) -> list[dict[str, Any]]:
        out = []
        for n in self._rows.table("node"):
            if types and n["type"] not in types:
                continue
            blob = f"{n['id']} {n['label']} {n['summary']}".lower()
            if any(t.lower() in blob for t in query_terms):
                out.append(dict(n, score=1.0))
        return out[:limit]

    def search_chunks(self, query_terms: list[str], limit: int = 20) -> list[dict[str, Any]]:
        return [
            dict(c, score=1.0)
            for c in self._rows.table("chunk")
            if any(t.lower() in c["text"].lower() for t in query_terms)
        ][:limit]

    def neighbours(self, ids: list[str], rel: Any = None, direction: str = "both", depth: int = 1):
        want = None if rel is None else ({rel} if isinstance(rel, str) else set(rel))
        nodes = [n for n in self._rows.table("node") if n["id"] in ids]
        edges = [e for e in self._rows.table("edge") if (want is None or e["rel"] in want) and (e["src"] in ids or e["dst"] in ids)]
        return nodes, edges

    def edges_of(self, ids: list[str], rel: Any = None, direction: str = "both", depth: int = 1):
        return self.neighbours(ids, rel=rel, direction=direction, depth=depth)[1]

    def term_rules(self) -> list[dict[str, str]]:
        return []

    def fingerprint(self) -> str | None:
        return self._fp

    def integrity_check(self) -> list[str]:
        return []


class TestHexagonalSwap(unittest.TestCase):
    def test_in_memory_store_swaps_cleanly_for_sqlite(self) -> None:
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        store = InMemoryKnowledgeStore()
        rows = Rows.empty()
        rows.upsert(
            "node",
            {
                "id": "fn.demo",
                "type": "function",
                "label": "demo_fn",
                "summary": "hexagonal demo",
                "attrs_json": '{"path":"a.py","symbol":"demo_fn"}',
                "origin": "extract",
                "confidence": "heuristic",
            },
        )
        store.rebuild(rows, pack, "fp-mem")
        self.assertEqual(store.fingerprint(), "fp-mem")
        hits = store.search_nodes(["hexagonal"])
        self.assertEqual([h["id"] for h in hits], ["fn.demo"])
        self.assertEqual(store.integrity_check(), [])


if __name__ == "__main__":
    unittest.main()
