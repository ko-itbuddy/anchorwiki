"""The same question before a change through the commands that people use, on a wiki with code, a table, a rule and tickets."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from scripts import add_source, answer, build, extract, fetch, ingest, init, pack, query, record
from tests.living_codec import WikiCodec
from tests.test_peers import run
from tests.test_relations_never_cut import commit
from tests.test_ticket_relations import RELATES, Wiki as Tickets, out

ROOT = Path(__file__).resolve().parents[1]
TABLE, COLUMN, TICKET = "table.db/shop.orders", "column.db/shop.orders.state_code", "ticket.jira-shop-7"
CODE = "".join(f"def {name}(rows):\n    return rows\n" for name in ("close_order", "read_order", "nightly_run", "read_state_code"))


class ThroughTheCommands(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(top / "c"), GUNGYE_WIKI_CACHE_DIR=str(top / "k")))
        cls.kb = str(top / "kb")
        cls.do(init, "--pack", "code-repo")
        cls.do(pack, "add", str(ROOT / "packs" / "jira-tickets"))
        for folder in ("shop", "rules", "units"):
            (top / folder).mkdir()
        (top / "shop" / "shop.py").write_text(CODE, encoding="utf-8")
        (top / "rules" / "orders.md").write_text("# Orders\n\n## States\nAn order is open, paid or closed.\n", encoding="utf-8")
        commit(top / "shop", ("init", "-q", "-b", "main"))
        for key, links in (("SHOP-7", (out(RELATES, "SHOP-8"),)), ("SHOP-8", ())):
            Tickets.ticket(SimpleNamespace(units=top / "units"), key, links=links)
        cls.do(add_source, "shop", str(top / "shop"), "--kind", "code", "--branch", "main")
        cls.do(add_source, "rules", str(top / "rules"), "--kind", "doc")
        cls.do(add_source, "tickets", str(top / "units"), "--kind", "design")
        for command in (fetch, ingest, extract):
            cls.do(command)
        codec, dumps = WikiCodec(), str(top / "kb" / "dumps")
        rows = codec.read(dumps)
        ids = {str(n["label"]): str(n["id"]) for n in rows.table("node") if n["type"] == "function"}
        proof = next(e for e in rows.table("evidence") if e["row_key"] == f"node:{ids['close_order']}")
        for key, kind, label, attrs in ((TABLE, "table", "orders", {"database": "db", "schema": "shop"}), (COLUMN, "column", "orders.state_code", {"type": "text"})):
            rows.upsert("node", dict(id=key, type=kind, label=label, summary="", attrs_json=json.dumps(attrs), origin="extract", confidence="heuristic"))
            rows.upsert("evidence", dict(proof, row_key=f"node:{key}"))
        for src, rel, dst in ((TABLE, "has", COLUMN), (ids["close_order"], "updates", TABLE), (ids["read_order"], "reads", TABLE), (ids["nightly_run"], "calls", ids["close_order"])):
            rows.upsert("edge", dict(src=src, rel=rel, dst=dst, origin="extract", confidence="heuristic"))
            rows.upsert("evidence", dict(proof, row_key=f"edge:{src}|{rel}|{dst}"))
        codec.write(dumps, rows)
        cls.do(build)
        by_hand = {"origin": "agent", "confidence": "heuristic"}
        rule = {"id": "requirement.states", "type": "requirement", "label": "states of an order", "summary": "", "attrs_json": "{}", **by_hand}
        cls.do(record, "node", "--json", json.dumps(rule), "--evidence", "rules:orders.md:States")
        for src, rel in (("requirement.states", "specifies"), (TICKET, "changes")):
            cls.do(record, "edge", "--json", json.dumps({"src": src, "rel": rel, "dst": COLUMN, **by_hand}), "--evidence", "rules:orders.md:States")

    @classmethod
    def do(cls, command, *args: str) -> str:
        code, said = run(command, *args, "--kb", cls.kb)[:2]
        if code:
            raise AssertionError((command.__name__, args, code, said))
        return said

    def test_a_column_named_in_an_ordinary_question(self) -> None:
        for command in (answer, query):
            said = self.do(command, "orders.state_code 컬럼 바꾸면 뭐 봐야 해?")
            for wanted in ("close_order", "read_order", "nightly_run", "requirement.states", "ticket.jira-shop-7", "shop:shop.py:"):
                self.assertIn(wanted, said, command.__name__)
            self.assertNotRegex(said, r"관계 -\d")

    def test_json_holds_the_same_and_a_table_starts_at_its_columns(self) -> None:
        said = self.do(answer, "orders 테이블을 고치기 전에 살펴볼 곳은?", "--format", "json")
        one, *starts = json.loads(said[said.index("{"):])["relations"]
        self.assertEqual((one["id"], [s["id"] for s in starts]), (TABLE, [COLUMN]))
        self.assertEqual([(k["rel"], k["total"]) for k in one["look"]["further"]], [("calls", 1)])

    def test_a_short_answer_names_the_lines_of_the_whole_list(self) -> None:
        said = self.do(answer, "orders.state_code 컬럼 바꾸면 뭐 봐야 해?", "--max-bytes", "3800")
        self.assertTrue("ticket.jira-shop-7" in said or "read 1a" in said, said)


if __name__ == "__main__":
    unittest.main()
