"""The tables that the Peewee models make: their names, columns, keys, indexes and rules. All values are invented."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.models import ITEM, MODELS  # noqa: E402
from kagkit.adapters.store.rows import Writing, make_tables  # noqa: E402
from kagkit.domain.layer_rules import check_module_imports  # noqa: E402
from kagkit.domain.model import SIDE_SPECS  # noqa: E402
from tests.made_tables import make, make_core, outline  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
ONLY_IN_FILES = ("note", "deleted_row")  # no database holds a table of them
STORED = {model._meta.table_name: model for name, model in (("item", ITEM), *MODELS.items()) if name not in ONLY_IN_FILES}
NUMBERED = ("source", "node", "edge_row", "evidence_row", "chunk_row", "chunk_node_row", "concept", "concept_rel_row", "term_row",
            "node_concept_row", "review_row", "schema_migration")
NAMED_IN_ITEM = ("source", "node", "concept", "edge_row", "chunk_node_row", "concept_rel_row", "term_row", "node_concept_row")
# The triggers of `tables.py`, and one for each node type and time of `trg_node_attrs_<n>_<time>`.
TRIGGERS = {
    *(f"{t}_item" for t in NAMED_IN_ITEM), *(f"{t}_item_gone" for t in NAMED_IN_ITEM), *(f"{t}_number_stays" for t in NUMBERED),
    "evidence_row_not_reviewable", "review_row_not_reviewable",
    *(f"trg_{what}_{time}" for what in ("edge_attrs", "edge_endpoints", "edge_pair", "evidence_type") for time in ("insert", "update")),
    "trg_review_no_update", "trg_review_no_delete",
}
# Rows that one rule each refuses: table, what differs from a right row, the rule as SQLite names it.
_TOOL = {"confidence": "tool-checked", "origin": "agent"}
WRONG: tuple[tuple[str, dict[str, Any], str], ...] = (
    ("source", {"name": "a|b"}, "key_form"), ("source", {"settings_json": "{"}, "settings_json"),
    ("node", {"id": "a\nb"}, "key_form"), ("node", {"attrs_json": "{"}, "attrs_json"), ("node", {"attrs_json": "[]"}, "attrs_json"),
    ("node", _TOOL, "tool_checked_by_tool"),
    ("edge_row", _TOOL, "tool_checked_by_tool"), ("edge_row", {"src": 5, "dst": 5}, "to_itself"), ("edge_row", {"attrs_json": "[]"}, "attrs_json"),
    ("evidence_row", {"seq": 0}, "count_from_one"), ("evidence_row", {"locator_json": "{"}, "locator_json"),
    ("evidence_row", {"anchor_json": "{"}, "anchor_json"),
    ("chunk_row", {"chunk_id": "a\rb"}, "key_form"), ("chunk_row", {"locator_json": "{"}, "locator_json"),
    ("chunk_row", {"anchor_json": "{"}, "anchor_json"),
    ("chunk_node_row", _TOOL, "tool_checked_by_tool"),
    ("concept", {"key": "a|b"}, "key_form"), ("concept", {"key": " \t　"}, "key_empty"),
    ("concept", {"confidence": "tool-checked"}, "tool_checked_by_tool"),
    ("concept_rel_row", {"confidence": "tool-checked"}, "tool_checked_by_tool"),
    ("term_row", {"term": "Word"}, "word_small"), ("term_row", {"term": "a|b"}, "key_form"), ("term_row", _TOOL, "tool_checked_by_tool"),
    ("node_concept_row", {"confidence": "tool-checked"}, "tool_checked_by_tool"),
    ("review_row", {"round": 0}, "count_from_one"), ("review_row", {"row_sha256": "0" * 63}, "review_hash"),
    ("review_row", {"row_sha256": "Z" * 64}, "review_hash"), ("review_row", {"row_sha256": "0" * 64 + "\0"}, "review_hash"),
    ("schema_migration", {"version": "a|b"}, "key_form"), ("former_name_row", {"name": "a|b"}, "key_form"),
    ("row_time", {"elsewhere": 2}, "elsewhere IN (0, 1)"),
)


def right_row(conn: sqlite3.Connection, table: str) -> dict[str, Any]:
    row: dict[str, Any] = {name: 1 if kind == "INTEGER" else "x" for _, name, kind, *_ in conn.execute(f'PRAGMA table_xinfo("{table}")')}
    row.update({c: "{}" for c in row if c.endswith("_json")})
    given = {"row_sha256": "0" * 64, "confidence": "heuristic", "origin": "extract", "dst": 2}
    return {c: given.get(c, value) for c, value in row.items()}


def put(conn: sqlite3.Connection, table: str, row: dict[str, Any]) -> str:
    """"" when the row is taken (and taken out again), else what SQLite says."""
    try:
        conn.execute(f'INSERT INTO "{table}" ({", ".join(row)}) VALUES ({", ".join("?" * len(row))})', list(row.values()))
    except sqlite3.IntegrityError as exc:
        return str(exc)
    conn.execute(f'DELETE FROM "{table}"')
    return ""


class TestModels(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = self.enterContext(closing(sqlite3.connect(":memory:", isolation_level=None)))

    def triggers(self, conn: sqlite3.Connection) -> set[str]:
        return {name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}

    def test_every_table_is_as_the_search_and_a_select_of_a_caller_know_it(self) -> None:
        """`made_tables.json` says each table in a few words. A change there is a change for whoever asks with SQL."""
        make(self.conn, PACK)
        known = json.loads((ROOT / "tests" / "made_tables.json").read_text(encoding="utf-8"))
        found = outline(self.conn)
        self.assertEqual(sorted(found), sorted(known))
        for table in known:
            with self.subTest(table=table):
                self.assertEqual(found[table], known[table])

    def test_the_triggers(self) -> None:
        make(self.conn, PACK)
        found = {n for n in self.triggers(self.conn) if not n.startswith("trg_node_attrs_")}
        self.assertEqual(found | {"trg_edge_pair_insert", "trg_edge_pair_update"}, TRIGGERS)  # this pack joins no types

    def test_a_wrong_row_is_refused(self) -> None:
        make_core(self.conn)
        for name in self.triggers(self.conn):
            self.conn.execute(f'DROP TRIGGER "{name}"')  # the rules of the tables alone
        for table in STORED:
            with self.subTest(table=table):
                self.assertEqual(put(self.conn, table, right_row(self.conn, table)), "")
        for table, wrong, rule in WRONG:
            with self.subTest(table=table, wrong=wrong):
                self.assertEqual(put(self.conn, table, {**right_row(self.conn, table), **wrong}), f"CHECK constraint failed: {rule}")
        for table, told in outline(self.conn).items():
            if table in STORED:
                with self.subTest(table=table):
                    self.assertEqual(len({rule for t, _, rule in WRONG if t == table}), told["checks"])

    def test_the_indexes_of_passages_serve_their_questions(self) -> None:
        make_core(self.conn)
        for where, index in (("source = 1 AND json_extract(locator_json, '$.doc_id') = 'd'", "chunk_by_doc"), ("parent = 1", "chunk_by_parent")):
            with self.subTest(index=index):
                self.assertIn(index, self.conn.execute(f"EXPLAIN QUERY PLAN SELECT text FROM chunk_row WHERE {where}").fetchall()[0][3])

    def test_the_tables_of_the_files_alone(self) -> None:
        make_tables(Writing(self.conn), [MODELS[table] for table in ONLY_IN_FILES])
        for table, told in outline(self.conn).items():
            columns, key = SIDE_SPECS[table]
            with self.subTest(table=table):
                self.assertEqual([c.split(":")[0] for c in str(told["columns"]).split()], ["uid", *columns])
                self.assertEqual((told["indexes"], told["kind"]), ([f"u {','.join(key)} unique"], "table strict"))


class TestWhereThePeeweeIs(unittest.TestCase):
    def test_only_the_store_imports_it(self) -> None:
        for layer, module in (("domain", "x.py"), ("ports", "x.py"), ("application", "x.py"), ("scripts", "x.py"), ("adapters", "fs.py")):
            for line in ("import peewee", "from playhouse.sqlite_ext import JSONField"):
                with self.subTest(module=module, line=line):
                    self.assertTrue(check_module_imports(layer, module, line))
        self.assertEqual(check_module_imports("adapters", "store/x.py", "import peewee"), [])

    def loaded(self, code: str, *named: str) -> list[str]:
        """Which of these modules another process has after this code."""
        done = subprocess.run([sys.executable, "-c", f"import sys\n{code}\nprint(*(m for m in {named!r} if m in sys.modules))"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.split()

    def test_a_question_loads_it_and_nothing_that_only_writes_need(self) -> None:
        only_writes = ("kagkit.adapters.store.models", "kagkit.adapters.store.rows", "kagkit.adapters.store.sync")
        self.assertEqual(self.loaded("import scripts.answer", "scripts.answer", "peewee", "pydantic", "pydantic_core", *only_writes), ["scripts.answer", "peewee"])

    def test_no_hook_loads_it(self) -> None:
        hooks = sorted((ROOT / "agent-src" / "hooks").glob("*.py"))
        self.assertTrue(hooks)
        for hook in hooks:
            with self.subTest(hook.name):
                load = f"sys.path.insert(0, {str(hook.parent)!r})\nimport {hook.stem}"
                self.assertEqual(self.loaded(load, hook.stem, "peewee", "pydantic", "kagkit.adapters", "kagkit.application"), [hook.stem])


if __name__ == "__main__":
    unittest.main()
