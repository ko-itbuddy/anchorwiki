"""A condition on an attribute finds its rows by the value, in a pack of one's own too: not by reading every row of a type."""

from __future__ import annotations

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.filtered import left  # noqa: E402
from gungye_wiki.adapters.store.opened import _SPELLING  # noqa: E402
from gungye_wiki.adapters.store.read_models import NODE  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.domain.filters import Page, Where, parse_condition  # noqa: E402
from gungye_wiki.domain.model import Rows, canonical_json  # noqa: E402
from gungye_wiki.domain.pack_schema import FieldSpec, NodeTypeSpec  # noqa: E402

FIELDS = {name: FieldSpec(name, kind, required=False) for name, kind in {"stage": "text", "pages": "int", "due": "date", "paid": "bool"}.items()}
BASE = TomlPackLoader().load(str(ROOT / "packs" / "policy-docs"))
PACK = replace(BASE, term_rules=(), node_types={**BASE.node_types, **{t: NodeTypeSpec(t, t, dict(FIELDS)) for t in ("book", "letter")}})
CONDITIONS = ("stage = open", "stage != done", "stage in open,late", "stage ~ PE", "pages < 20", "pages >= 90", "due <= 2026-02-01", "paid = true")


def attributes(i: int) -> dict[str, Any]:
    held = {"stage": ("done", "open", "late")[i % 3], "pages": i, "due": f"2026-{1 + i % 12:02}-01", "paid": i % 2 == 0}
    return {name: value for at, (name, value) in enumerate(held.items()) if (i + at) % 5}  # some have no value


class ConditionsByValueTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.attrs = {(t, f"{t}.n{i}"): attributes(i) for t in ("book", "letter") for i in range(100)}
        rows = Rows.empty()
        rows.set_table("node", [
            {"id": i, "type": t, "label": i, "summary": "", "attrs_json": canonical_json(held), "origin": "extract", "confidence": "heuristic"}
            for (t, i), held in cls.attrs.items()])
        cls.store = SqliteStore(str(Path(cls.enterClassContext(tempfile.TemporaryDirectory())) / "test.db"))
        cls.store.rebuild(rows, PACK, "fp", discard=True)

    def plan(self, where: Where) -> list[str]:
        sql, values = _SPELLING.get_sql_context().sql(NODE.select(NODE.id).where(*left(where))).query()
        with self.store._read() as conn:
            return [step[3] for step in conn.execute("EXPLAIN QUERY PLAN " + sql, values)]

    def test_the_value_leads_and_the_type_only_checks(self) -> None:
        for text in CONDITIONS:
            with self.subTest(text):
                plan = self.plan(Where(types=("book",), conditions=(parse_condition(text, PACK, ("book",)),)))
                self.assertTrue(any("node_attr_by_val (field=?" in step for step in plan), plan)
                self.assertFalse([step for step in plan if "node_by_type" in step or step.startswith("SCAN")], plan)

    def test_the_rows_are_those_that_the_condition_holds_for(self) -> None:
        for text in CONDITIONS:
            for types in ((), ("book",), ("book", "letter")):
                for unknown in (False, True):
                    with self.subTest(text, types=types, unknown=unknown):
                        asked = parse_condition(text, PACK, types)
                        wanted = {i for (t, i), held in self.attrs.items() if not types or t in types
                                  if (yes := asked.holds(held.get(asked.field))) or yes is None and unknown}
                        where = Where(types=types, conditions=(asked,), include_unknown=unknown)
                        self.assertEqual(self.store.matching(where), wanted)
                        self.assertEqual(set(self.store.list_nodes(where, Page("pages", False, 300, ""))), wanted)

    def test_a_type_alone_is_found_by_the_index_of_types(self) -> None:
        self.assertIn("node_by_type", " ".join(self.plan(Where(types=("book",)))))

    def test_a_grade_or_a_verdict_starts_at_an_index_and_finds_all_its_rows(self) -> None:
        every = {i for _, i in self.attrs}
        for where, index, wanted in (
            (Where(confidences=("heuristic",)), "node_by_type (type=? AND confidence=?)", every),
            (Where(confidences=("confirmed",)), "node_by_type (type=? AND confidence=?)", set()),
            (Where(reviewed=("no",)), "PRIMARY KEY (verdict=?)", every),
            (Where(reviewed=("pass", "refuted")), "PRIMARY KEY (verdict=?)", set()),
        ):
            with self.subTest(where.said()):
                plan = self.plan(where)
                self.assertTrue(any(index in step for step in plan), plan)
                self.assertFalse([step for step in plan if step.startswith("SCAN")], plan)
                self.assertEqual(self.store.matching(where), wanted)


if __name__ == "__main__":
    unittest.main()
