"""Shared database groups control table identity, candidates and reassignment."""

from __future__ import annotations

import unittest
from typing import Any

import tests  # noqa: F401

from gungye_wiki.adapters.table_access.java import JavaTableReader
from gungye_wiki.application.db_kb_uc import DdlSetting, _connection_targets, _same_name_notices
from gungye_wiki.application.db_write_uc import DbFacts, _reassign
from gungye_wiki.domain.db_schema import AddColumn, Catalog, Column, Place, SourceDdl, Statement, Table, TableName, table_id
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.row_hash import compute_row_sha256, row_key_for_row
from gungye_wiki.domain.table_access import READ, Target, own_tables


class TestSharedDatabaseGroups(unittest.TestCase):
    def test_duplicate_create_unions_columns_and_reports_type_mismatch(self) -> None:
        catalog = Catalog()
        for source, kind, extra in (("one", "INT", "title"), ("two", "BIGINT", "quantity")):
            place = Place("schema.sql", 2, 5, source)
            columns = tuple(AddColumn(Column(name, sql_type, place)) for name, sql_type in (("id", kind), (extra, "TEXT")))
            statement = Statement("create", place, "CREATE TABLE", TableName("", "item"), changes=columns)
            catalog.apply(SourceDdl(source, "shared", "shop", (("schema.sql", (statement,)),)))
        table = catalog.tables["shared", "shop", "item"]
        self.assertEqual([(c.name, c.place.source) for c in table.columns], [("id", "one"), ("title", "one"), ("quantity", "two")])
        gap, = [g for g in catalog.gaps if g.reason == "column-type-mismatch"]
        self.assertEqual(gap.place.source, "two")
        self.assertIn("item.id: INT (one/schema.sql:2) vs BIGINT", gap.detail)

    def test_explicit_cross_group_binding_offers_no_target(self) -> None:
        settings = {source: DdlSetting(group, "shop", (), shared=True)
                    for source, group in (("app", "blue"), ("blue-db", "blue"), ("red-db", "red"))}
        _, targets = _connection_targets("app", settings, {
            "db:blue": ("blue-db", "shop", True), "db:red": ("red-db", "shop", True),
        }, lambda source, schema, exact: Target((settings[source].group,), schema, exact, True))
        self.assertEqual(targets["db:blue"].groups, ("blue",))
        self.assertEqual(targets["db:red"].groups, ())

    def test_ungrouped_same_name_notice(self) -> None:
        notices: list[str] = []
        facts = DbFacts(tables=[Table(source, "shop", "item", Place("schema.sql", 1, 2, source))
                                for source in ("one", "two", "three")])
        _same_name_notices(facts, {"three": DdlSetting("isolated", "shop", (), shared=True)}, notices.append)
        notice, = notices
        self.assertIn("same-name tables exist in 1 other sources", notice)
        self.assertIn("add_source.py --settings", notice)

    def test_entity_only_source_uses_group_identity(self) -> None:
        use = JavaTableReader().read({"Item.java": 'import jakarta.persistence.*; @Entity @Table(name="item") public class Item { private Long id; }'})
        local = own_tables("api", use.named, (), group="shared", default_schema="shop")
        self.assertEqual(set(local.shown), {("shared", "shop", "item")})

    def test_relation_and_matching_review_move_to_new_table(self) -> None:
        old, new = (table_id((group, "shop", "item")) for group in ("old", "shared"))
        node = {"id": old, "type": "table", "label": "item", "summary": "", "attrs_json": {},
                "origin": "extract", "confidence": "heuristic"}
        edge = {"src": "function.api/F.java::F.find", "rel": READ, "dst": old, "origin": "agent", "confidence": "heuristic"}
        edge_key = row_key_for_row("edge", edge)
        proof = self._proof(f"node:{old}", "db", "schema.sql")
        call = self._proof(edge_key, "api", "F.java")
        review = {"row_key": edge_key, "round": 1, "verdict": "pass", "reason": "same call",
                  "reviewer_checklist_version": "1", "reviewed_at": "2026-01-01T00:00:00Z",
                  "row_sha256": compute_row_sha256("edge", edge, [call])}
        rows = Rows({"node": [node], "edge": [edge], "evidence": [proof, call], "review": [review]})
        updated, _, _, counts = _reassign(rows, {f"node:{new}": ("node", {**node, "id": new}, [rows.get("evidence", (f"node:{old}", 1)) or {}])})
        moved, = updated.table("edge")
        verdict, = updated.table("review")
        self.assertEqual(moved["dst"], new)
        self.assertEqual(verdict["row_key"], row_key_for_row("edge", moved))
        self.assertEqual(verdict["row_sha256"], compute_row_sha256("edge", moved, updated.find("evidence", row_key=verdict["row_key"])))
        self.assertEqual((counts["reassigned_tables"], counts["moved_relations"], counts["moved_reviews"]), (1, 1, 1))

    @staticmethod
    def _proof(key: str, source: str, path: str) -> dict[str, Any]:
        return {"row_key": key, "seq": 1, "kind": "code", "source": source,
                "locator_json": f'{{"path": "{path}", "line": 2}}', "anchor_json": "{}"}
