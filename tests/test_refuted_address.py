"""A relation that a tool joined by an address stands only as long as the address does."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.refuted import without_refuted  # noqa: E402
from gungye_wiki.domain.row_hash import compute_row_sha256  # noqa: E402

CALL, ROUTE = "fn.web/src/orders.ts::list", "route.api/GET /v1/orders"
FIND = "fn.api/src/Orders.java::Orders.find"


class RefutedAddressTest(unittest.TestCase):
    def setUp(self) -> None:
        self.rows = Rows()

    def binding(self, base: str, server: str = "api", prefix: str = "/v1", client: str = "web", refuted: bool = False) -> None:
        row = {
            "id": f"bind.{client}/{base}", "type": "binding", "label": base, "summary": "", "origin": "agent", "confidence": "confirmed",
            "attrs_json": json.dumps({"client": client, "base": base, "server": server, "prefix": prefix})}
        self.rows.upsert("node", row)
        if refuted:
            self.rows.upsert("review", {
                "row_key": f"node:{row['id']}", "round": 1, "verdict": "refuted", "reason": "another server",
                "row_sha256": compute_row_sha256("node", row, []), "reviewer_checklist_version": "1", "reviewed_at": "2026-01-01T00:00:00Z"})

    def left(self, src: str = CALL, rel: str = "requests", dst: str = ROUTE, origin: str = "extract", confidence: str = "tool-checked") -> str:
        """The grade that a reader sees, "" when the relation is out."""
        self.rows.upsert("edge", {"src": src, "rel": rel, "dst": dst, "origin": origin, "confidence": confidence})
        return next((e["confidence"] for e in without_refuted(self.rows).table("edge") if e["src"] == src and e["dst"] == dst), "")

    def test_it_is_out_whatever_its_grade(self) -> None:
        self.binding("API_URL", refuted=True)
        for grade in ("heuristic", "tool-checked", "confirmed"):
            with self.subTest(grade):
                self.assertEqual(self.left(confidence=grade), "")

    def test_a_sound_address_keeps_it(self) -> None:
        self.binding("API_URL")
        self.binding("SHOP_URL", server="shop", refuted=True)
        self.binding("OLD_URL", prefix="/old", refuted=True)
        self.assertEqual(self.left(), "tool-checked")

    def test_nobody_can_tell_which_of_two_addresses_joined_it(self) -> None:
        self.binding("API_URL")
        self.binding("OLD_URL", refuted=True)
        self.assertEqual(self.left(), "heuristic")
        self.assertEqual(self.left(confidence="confirmed"), "confirmed")  # reviewed itself

    def test_its_address_was_changed_or_deleted(self) -> None:
        self.assertEqual(self.left(), "heuristic")
        self.binding("API_URL", server="shop")
        self.assertEqual(self.left(), "heuristic")

    def test_what_a_model_wrote_stands_for_itself(self) -> None:
        self.binding("API_URL", refuted=True)
        self.assertEqual(self.left(origin="agent", confidence="confirmed"), "confirmed")

    def test_a_table_under_the_name_of_a_group(self) -> None:
        table = "table.stores/shop/orders"
        self.binding("db:default", server="db", prefix="", client="api")
        self.assertEqual(self.left(FIND, "reads", table), "tool-checked")
        self.binding("db:default", server="db", prefix="", client="api", refuted=True)
        self.assertEqual(self.left(FIND, "reads", table), "")
        self.binding("db:other", server="db", prefix="", client="api")
        self.assertEqual(self.left(FIND, "reads", table), "heuristic")

    def test_a_queue_of_the_source_itself_needs_no_address(self) -> None:
        self.assertEqual(self.left(FIND, "publishes", "queue.api/rabbit/orders"), "tool-checked")
        self.assertEqual(self.left(FIND, "publishes", "queue.jobs/rabbit/orders"), "heuristic")
        self.binding("mq:rabbit", server="jobs", prefix="", client="api", refuted=True)
        self.assertEqual(self.left(FIND, "publishes", "queue.jobs/rabbit/orders"), "")

    def test_the_stored_rows_stay_as_they_are(self) -> None:
        self.assertEqual(self.left(), "heuristic")
        self.assertEqual([e["confidence"] for e in self.rows.table("edge")], ["tool-checked"])


if __name__ == "__main__":
    unittest.main()
