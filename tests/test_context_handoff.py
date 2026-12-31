"""Handoff references and their lifecycle."""

from __future__ import annotations

import hashlib
import unittest
from dataclasses import replace

from kagkit.application.context_handoff_uc import collect, inspect
from kagkit.domain.context_handoff import Handoff
from kagkit.domain.disclosure import Peer
from kagkit.domain.peer_items import PeerItem, PeerReading


def _item(id_: str, kind: str, label: str) -> PeerItem:
    return PeerItem(id_, kind, label, "Source text stays in the KB", "{}", "heuristic", "", False,
                    hashlib.sha256(id_.encode()).hexdigest(),
                    ({"source": "example", "anchor_json": '{"commit":"abc"}'},))


class HandoffTest(unittest.TestCase):
    def setUp(self) -> None:
        items = [_item("d", "decision", "Cart checkout"), _item("s", "spec", "Cart API"),
                 _item("c", "function", "Cart validation"), _item("q", "question", "Cart timeout")]
        self.reading = PeerReading(Peer("Shop", "shop-id"), {one.id: one for one in items})

    def test_round_trip_selection_and_budget(self) -> None:
        pack = collect("cart 결제", [self.reading], {}, include=["shop-id/q"], exclude=["s"], max_bytes=450)
        self.assertEqual(Handoff.read(pack.text()), pack)
        self.assertEqual(pack.items[0].item, "q")
        self.assertNotIn("s", [ref.item for ref in pack.items])
        self.assertNotIn("Source text", pack.text())
        self.assertLessEqual(len(pack.text().encode("utf-8")), 450)
        self.assertGreater(pack.omitted, 0)
        with self.assertRaisesRegex(ValueError, "byte budget"):
            collect("cart", [self.reading], {}, max_bytes=60)

    def test_upstream_drift(self) -> None:
        pack = collect("cart", [self.reading], {}, max_bytes=3800)
        items = self.reading.items
        edited = replace(self.reading, items={
            "d": replace(items["d"], sha256="0" * 64),
            "s": replace(items["s"], evidence=({"source": "example", "anchor_json": '{"commit":"new"}'},)),
            "q": items["q"],
        })
        report = {one["item"]: one for one in inspect(pack, lambda _: edited, {})}
        self.assertEqual({item: row["status"] for item, row in report.items()},
                         {"d": "changed", "s": "changed", "c": "gone", "q": "same"})
        self.assertIn("revision", report["s"]["detail"])
        unavailable = replace(edited, peer=replace(edited.peer, problem="origin unreachable"))
        for one in inspect(pack, lambda _: unavailable, {}):
            self.assertEqual(one["status"], "unchecked")
            self.assertNotIn("summary", one)
