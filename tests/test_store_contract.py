"""Store contract suite run against every registered KnowledgeStore adapter."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.jsonfile_store import JsonFileStore  # noqa: E402
from kagkit.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from kagkit.domain.model import Change, Rows  # noqa: E402


def _make_store_factories() -> list[tuple[str, Callable[[Path], object]]]:
    return [
        ("sqlite", lambda d: SqliteStore(str(d / "kb.db"))),
        ("jsonfile", lambda d: JsonFileStore(str(d / "jsonstore.json"))),
    ]


def _sample_rows() -> Rows:
    rows = Rows.empty()
    rows.upsert(
        "source",
        {
            "name": "s1",
            "kind": "code",
            "location": "../code",
            "main_branch": "main",
            "settings_json": "{}",
        },
    )
    rows.upsert(
        "node",
        {
            "id": "fn.a",
            "type": "function",
            "label": "check_refund_window",
            "summary": "Check 7 day refund window",
            "attrs_json": '{"path":"refunds.py","symbol":"check_refund_window"}',
            "origin": "extract",
            "confidence": "heuristic",
        },
    )
    rows.upsert(
        "node",
        {
            "id": "fn.b",
            "type": "function",
            "label": "refund_payment",
            "summary": "Refund charged amount",
            "attrs_json": '{"path":"payments.py","symbol":"refund_payment"}',
            "origin": "extract",
            "confidence": "heuristic",
        },
    )
    rows.upsert(
        "edge",
        {
            "src": "fn.a",
            "rel": "calls",
            "dst": "fn.b",
            "origin": "extract",
            "confidence": "heuristic",
        },
    )
    rows.upsert(
        "chunk",
        {
            "chunk_id": "c1",
            "source": "s1",
            "locator_json": '{"line":1,"line_end":3,"path":"refunds.py"}',
            "anchor_json": '{"commit":"abc123"}',
            "parent_id": None,
            "text": "def check_refund_window(order): return order.paid_days_ago <= 7",
        },
    )
    rows.upsert(
        "chunk_node",
        {
            "chunk_id": "c1",
            "node_id": "fn.a",
            "origin": "extract",
            "confidence": "heuristic",
        },
    )
    rows.upsert(
        "evidence",
        {
            "row_key": "node:fn.a",
            "seq": 1,
            "kind": "code",
            "source": "s1",
            "locator_json": '{"line":1,"line_end":3,"path":"refunds.py"}',
            "anchor_json": '{"commit":"abc123"}',
        },
    )
    return rows


class TestStoreContract(unittest.TestCase):
    def setUp(self) -> None:
        self.pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))

    def test_contract_all_stores(self) -> None:
        for name, factory in _make_store_factories():
            with self.subTest(store=name), tempfile.TemporaryDirectory() as tmp:
                store = factory(Path(tmp))
                # Empty store has no fingerprint and empty search results.
                self.assertIsNone(store.fingerprint())
                self.assertEqual(store.search_nodes(["refund"]), [])
                self.assertEqual(store.search_chunks(["refund"]), [])

                # Rebuild + load_all round trip + fingerprint.
                rows = _sample_rows()
                store.rebuild(rows, self.pack, "fp-test-123456")
                self.assertEqual(store.fingerprint(), "fp-test-123456")
                loaded = store.load_all()
                self.assertEqual(loaded.to_dict(), rows.to_dict())
                self.assertEqual(store.integrity_check(), [])

                # Search nodes and chunks.
                nhits = store.search_nodes(["refund"])
                self.assertTrue(any(h["id"] == "fn.a" for h in nhits), nhits)
                chits = store.search_chunks(["paid_days_ago"])
                self.assertTrue(any(h["chunk_id"] == "c1" for h in chits), chits)

                # Neighbours BFS.
                nodes, edges = store.neighbours(["fn.a"], rel="calls", direction="out", depth=1)
                self.assertEqual({n["id"] for n in nodes}, {"fn.a", "fn.b"})
                self.assertEqual(len(edges), 1)

                # Valid apply succeeds.
                ok_res = store.apply(
                    [
                        Change(
                            op="upsert",
                            table="node",
                            row={
                                "id": "fn.c",
                                "type": "function",
                                "label": "apply_coupon",
                                "summary": "Apply coupon discount",
                                "attrs_json": '{"path":"coupons.py","symbol":"apply_coupon"}',
                                "origin": "extract",
                                "confidence": "heuristic",
                            },
                        )
                    ],
                    self.pack,
                )
                self.assertTrue(ok_res.ok, ok_res.error)

                # Bad rows refused (unknown type, missing required field, self-loop, bad endpoint).
                bad_cases = [
                    Change(
                        op="upsert",
                        table="node",
                        row={
                            "id": "bad.type",
                            "type": "unknown_type",
                            "label": "x",
                            "summary": "",
                            "attrs_json": "{}",
                            "origin": "extract",
                            "confidence": "heuristic",
                        },
                    ),
                    Change(
                        op="upsert",
                        table="node",
                        row={
                            "id": "bad.attr",
                            "type": "function",
                            "label": "x",
                            "summary": "",
                            "attrs_json": '{"path":"a.py"}',  # missing required symbol
                            "origin": "extract",
                            "confidence": "heuristic",
                        },
                    ),
                    Change(
                        op="upsert",
                        table="node",
                        row={
                            "id": "bad.extra",
                            "type": "function",
                            "label": "x",
                            "summary": "",
                            "attrs_json": '{"path":"a.py","symbol":"x","extra":1}',
                            "origin": "extract",
                            "confidence": "heuristic",
                        },
                    ),
                    Change(
                        op="upsert",
                        table="edge",
                        row={
                            "src": "fn.a",
                            "rel": "calls",
                            "dst": "fn.a",
                            "origin": "extract",
                            "confidence": "heuristic",
                        },
                    ),
                ]
                for bad in bad_cases:
                    res = store.apply([bad], self.pack)
                    self.assertFalse(res.ok, msg=f"{name} should reject {bad}")

                # Review table is append-only.
                rev_row = {
                    "row_key": "node:fn.a",
                    "round": 1,
                    "verdict": "pass",
                    "row_sha256": "a" * 64,
                    "reason": "verified",
                    "reviewer_checklist_version": "1",
                    "reviewed_at": "2026-12-21T00:00:00+00:00",
                }
                self.assertTrue(store.apply([Change("upsert", "review", rev_row)], self.pack).ok)
                self.assertFalse(
                    store.apply(
                        [Change("upsert", "review", dict(rev_row, reason="mutated"))],
                        self.pack,
                    ).ok
                )
                self.assertFalse(
                    store.apply([Change("delete", "review", rev_row)], self.pack).ok
                )


if __name__ == "__main__":
    unittest.main()
