"""Gap answers can introduce a source-local name quoted in one cited line."""

from __future__ import annotations

import io
import json
import unittest
from contextlib import nullcontext, redirect_stdout
from typing import Any
from unittest.mock import Mock, patch

import tests  # noqa: F401

from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.application.gateway import put_row
from gungye_wiki.domain.db_schema import TableName, table_id
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.node_id import gap_id, new_id
from gungye_wiki.domain.proof import Lines
from gungye_wiki.domain.removal import Deletions
from gungye_wiki.domain.table_access import code_table_key
from gungye_wiki.domain.writer_rules import attrs_of
from scripts import map as map_script
from scripts import record


class TestRecordGapNewItems(unittest.TestCase):
    def setUp(self) -> None:
        self.ctx = Mock(kb_dir="wiki", dump_dir="wiki/dumps", pack=TomlPackLoader().load("packs/code-repo"))
        self.ctx.fs.resolve_path.return_value = "api"
        self.ctx.fs.exists.return_value = False
        self.src = new_id("function", "api", "load.py", "load")
        self.gap = gap_id("api", "load.py", "load", "table", {"rel": "reads", "raw": "dynamic"})
        self.edge = {"src": self.src, "rel": "reads", "dst": "orders", "origin": "agent", "confidence": "heuristic"}
        self.evidence = {"kind": "code", "source": "api", "locator_json": '{"path":"load.py","line":2,"line_end":2}',
                         "anchor_json": "{}"}
        self.code = Mock()
        self.code.read.return_value = [(Lines("api", "load.py", 2, 2), 'sql = "SELECT * FROM orders"')]
        reader = patch("gungye_wiki.application.proof_uc.CitedCode", return_value=self.code)
        adapters = patch.object(record, "make_evidence_adapters", return_value={"code": Mock()})
        for mocked in (reader, adapters):
            mocked.start()
            self.addCleanup(mocked.stop)

    def _rows(self, *, foreign: bool = False, reason: str = "table-dynamic") -> Rows:
        def node(node_id: str, kind: str, label: str, attrs: dict[str, Any]) -> dict[str, Any]:
            return {"id": node_id, "type": kind, "label": label, "summary": "",
                    "attrs_json": attrs, "origin": "extract", "confidence": "heuristic"}

        sources: list[dict[str, Any]] = [
            {"name": name, "kind": "code", "location": name, "main_branch": "main", "settings_json": {}}
            for name in ("api", "warehouse")
        ]
        nodes = [node(self.src, "function", "load", {"path": "load.py", "symbol": "load"}),
                 node(self.gap, "gap", reason, {"kind": "table", "rel": "reads", "from": self.src,
                                                "reason": reason, "tool": "ddl", "state": "open", "waits": 1})]
        if foreign:
            nodes.append(node(self._table("warehouse"), "table", "orders", {"database": "모름", "schema": "모름"}))
        return Rows({"source": sources, "node": nodes, "evidence": [{**self.evidence, "row_key": f"node:{self.gap}", "seq": 1}]})

    @staticmethod
    def _table(source: str) -> str:
        return table_id(code_table_key(source, TableName("", "orders")))

    def _answer(self, rows: Rows) -> Rows:
        edge = dict(self.edge)
        name = record._new_gap_name(rows, "edge", edge, "")
        found = record._gap_target(self.ctx, rows, "edge", edge, self.gap, name, [self.evidence])
        after, result, _ = put_row(rows, lambda: Deletions(()), self.ctx.pack, lambda rows, pack: [],
                                   "edge", edge, [self.evidence], gap_id=self.gap, found=found)
        self.assertTrue(result.ok, result.error)
        return after

    def test_new_table_has_its_own_evidence_and_closes_gap(self) -> None:
        after = self._answer(self._rows())
        local = self._table("api")
        self.assertEqual((after.get("node", (local,)) or {})["confidence"], "heuristic")
        self.assertEqual(attrs_of(after.get("node", (self.gap,)) or {})["state"], "filled")
        self.assertEqual((after.get("evidence", (f"node:{local}", 1)) or {})["source"], "api")

    def test_substring_on_cited_line_does_not_prove_a_table_name(self) -> None:
        self.code.read.return_value = [(Lines("api", "load.py", 2, 2), 'sql = "SELECT * FROM orders_archive"')]
        with self.assertRaisesRegex(record._Refused, "name missing from cited line"):
            self._answer(self._rows())

    def test_same_name_in_another_source_is_not_reused(self) -> None:
        after = self._answer(self._rows(foreign=True))
        edge, = after.table("edge")
        self.assertEqual(edge["dst"], self._table("api"))
        self.assertIsNotNone(after.get("node", (self._table("warehouse"),)))

    def test_new_route_id_uses_method_and_path(self) -> None:
        self.code.read.return_value = [(Lines("api", "load.py", 2, 2), '@get("/orders")')]
        row = {"id": "", "type": "route", "label": "", "summary": "", "attrs_json": {},
               "origin": "agent", "confidence": "heuristic"}
        record._gap_target(self.ctx, self._rows(), "node", row, self.gap, "GET /orders", [self.evidence])
        self.assertEqual(row["id"], new_id("route", "api", "GET /orders"))
        self.assertEqual(row["confidence"], "heuristic")

    def test_batch_dry_run_reports_reasons_without_keeping_unit(self) -> None:
        unit = Mock()
        unit.everything.return_value = self._rows()
        unit.deletions.return_value = Deletions(())
        self.ctx.codec.change.return_value = nullcontext(unit)
        self.ctx.codec.screen.side_effect = lambda after, _before, _written: (after, ())
        self.ctx.check_rows.return_value = []
        entry = {"table": "edge", "row": self.edge, "gap": self.gap, "evidence": ["api:load.py:2"]}
        bad = {**entry, "row": {**self.edge, "dst": "missing"}}
        output = io.StringIO()
        with (
            patch.object(record, "Path", return_value=Mock(read_text=Mock(return_value=json.dumps([entry, bad, None])))),
            patch.object(record, "load_kb_context", return_value=self.ctx),
            patch.object(record, "_cited_in", return_value=[self.evidence]),
            patch.object(record, "_fills", side_effect=lambda _ctx, _rows, _table, _row, cited, _gap: (cited, [], "")),
            patch.object(record, "_notes", return_value=[]),
            patch("gungye_wiki.application.evidence_gate_uc.stale_items", return_value=[]),
            patch("gungye_wiki.application.texts_uc.personal_rules", return_value=()),
            redirect_stdout(output),
        ):
            self.assertEqual(record._gaps_file("wiki", "answers.json", dry_run=True), 0)
        self.assertIn("accepted=1 rejected=2", output.getvalue())
        self.assertIn("name missing from cited line: 1", output.getvalue())
        self.assertIn("a line must be a JSON object", output.getvalue())
        unit.keep.assert_not_called()

    def test_tool_only_gap_has_hint_in_listing(self) -> None:
        output = io.StringIO()
        with patch.object(map_script, "_rows", return_value=self._rows(reason="parse-error")), redirect_stdout(output):
            self.assertEqual(map_script.print_gaps(self.ctx, None, False), 0)
        self.assertIn("[parse-error]", output.getvalue())
        self.assertIn("tool-only: Fix the syntax or parser configuration", output.getvalue())
        self.assertIn("rerun ddl.py", output.getvalue())
