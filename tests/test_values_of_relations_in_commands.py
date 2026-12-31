"""What a relation says of itself, from the ticket system or from `record.py` to the answer, and through a move, a deletion and its return."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.domain.model import canonical_json  # noqa: E402
from scripts import add_source, answer, build, delete, init, migrate, query, record, restore  # noqa: E402
from tests import sourced  # noqa: E402
from tests.living_codec import of_the_format_before  # noqa: E402
from tests.test_map_kb import run as run_script  # noqa: E402
from tests.test_ticket_relations import Wiki, out  # noqa: E402

TESTS = {"name": "Test", "outward": "tests", "inward": "is tested by"}
BLOCKS = {"src": "ticket.a", "rel": "blocks", "dst": "ticket.b", "origin": "agent", "confidence": "heuristic"}
WHY = {"reason": "API not ready", "since": "2026-12-01", "state": "open"}
SAID = "reason: API not ready; since: 2026-12-01; state: open"


class ValuesInCommandsTest(Wiki):
    def start(self) -> None:
        self.script(init, "--pack", "packs/jira-tickets")
        of_the_format_before(Path(self.kb))
        self.script(add_source, "tickets", str(self.units), "--kind", "design")
        self.take_in()

    def edges(self) -> dict[str, dict]:
        return {f"{e['src']} {e['rel']} {e['dst']}": e for e in self.rows().table("edge")}

    def write(self, row: dict) -> tuple[int, str, str]:
        return run_script(record.main, "edge", "--json", json.dumps(row), *sourced.a_line(self.kb), "--kb", self.kb)

    def test_from_the_writer_to_the_reader(self) -> None:
        self.ticket("SHOP-1", links=(out(TESTS, "SHOP-2"),))
        self.ticket("SHOP-2")
        self.start()
        (link,) = [e for e in self.rows().table("edge") if e["rel"] == "links_to"]
        self.assertNotIn("attrs_json", link)  # this format has no place for it
        for name in ("ticket.a", "ticket.b"):
            row = {"id": name, "type": "ticket", "label": f"Lamp {name[-1]}", "summary": "lamp", "origin": "agent", "confidence": "heuristic",
                   "attrs_json": {"unit_id": name, "ticket_key": name, "origin_url": "https://example.org"}}
            code, said, err = run_script(record.main, "node", "--json", json.dumps(row), *sourced.a_line(self.kb), "--kb", self.kb)
            self.assertEqual(code, 0, said + err)
        code, said, err = self.write({**BLOCKS, "attrs_json": WHY})
        self.assertNotEqual(code, 0)
        self.assertIn("migrate.py --format", said + err)

        self.script(migrate, "--format")
        self.script(build)
        code, said, err = run_script(record.main, "relations", "--between", "ticket.a", "ticket.b", "--kb", self.kb)
        self.assertIn("It can say, in `attrs_json`: reason (text), since (date), state (text).", said, err)
        code, said, err = self.write({**BLOCKS, "attrs_json": WHY})
        self.assertEqual(code, 0, said + err)
        code, said, err = self.write({**BLOCKS, "attrs_json": {"mood": "x"}})
        self.assertNotEqual(code, 0)
        self.assertIn("unknown field 'mood' for relation 'blocks'; there are: reason, since, state", said + err)
        self.take_in()
        edges = self.edges()
        self.assertEqual(edges["ticket.a blocks ticket.b"]["attrs_json"], canonical_json(WHY))
        self.assertEqual([e["attrs_json"] for e in edges.values() if e["rel"] == "links_to"], ['{"word":"tests"}'])

        self.assertIn(SAID, self.script(answer, "ticket.a"))
        self.assertIn(SAID, self.script(query, "ticket.a"))
        self.script(delete, "edge:ticket.a|blocks|ticket.b", "--reason", "a trial", "--apply")
        self.assertNotIn("ticket.a blocks ticket.b", self.edges())
        self.script(restore, "edge:ticket.a|blocks|ticket.b", "--apply")
        self.script(build)
        self.assertEqual(self.edges()["ticket.a blocks ticket.b"]["attrs_json"], canonical_json(WHY))


if __name__ == "__main__":
    unittest.main()
