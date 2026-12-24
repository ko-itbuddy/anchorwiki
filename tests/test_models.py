"""The Peewee models make the same stored tables as the program does today. All values are invented."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import peewee as pw  # noqa: E402

import tests  # noqa: E402,F401
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.models import ITEM, MODELS  # noqa: E402
from kagkit.adapters.store.tables import generate_sqlite_ddl  # noqa: E402
from kagkit.domain.layer_rules import check_module_imports  # noqa: E402
from kagkit.domain.model import SIDE_SPECS  # noqa: E402

DDL = generate_sqlite_ddl(TomlPackLoader().load(str(ROOT / "packs" / "code-repo")))
ONLY_IN_FILES = ("note", "deleted_row")  # no table of them is made today
STORED = {model._meta.table_name: model for name, model in (("item", ITEM), *MODELS.items()) if name not in ONLY_IN_FILES}
NUMBERED = ("source", "node", "edge_row", "evidence_row", "chunk_row", "chunk_node_row", "concept", "concept_rel_row", "term_row",
            "node_concept_row", "review_row", "schema_migration")
NAMED_IN_ITEM = ("source", "node", "concept", "edge_row", "chunk_node_row", "concept_rel_row", "term_row", "node_concept_row")
# The models make no trigger: these stay with `tables.py`, and one for each node type and time of `trg_node_attrs_<n>_<time>`.
TRIGGERS = {
    *(f"{t}_item" for t in NAMED_IN_ITEM), *(f"{t}_item_gone" for t in NAMED_IN_ITEM), *(f"{t}_number_stays" for t in NUMBERED),
    "evidence_row_not_reviewable", "review_row_not_reviewable",
    *(f"trg_{what}_{time}" for what in ("edge_endpoints", "edge_pair", "evidence_type") for time in ("insert", "update")),
    "trg_review_no_update", "trg_review_no_delete",
}
# Rows that one rule each refuses: table, what differs from a right row, the rule as SQLite names it.
_TOOL = {"confidence": "tool-checked", "origin": "agent"}
WRONG: tuple[tuple[str, dict[str, Any], str], ...] = (
    ("source", {"name": "a|b"}, "key_form"), ("source", {"settings_json": "{"}, "settings_json"),
    ("node", {"id": "a\nb"}, "key_form"), ("node", {"attrs_json": "{"}, "attrs_json"), ("node", {"attrs_json": "[]"}, "attrs_json"),
    ("node", _TOOL, "tool_checked_by_tool"),
    ("edge_row", _TOOL, "tool_checked_by_tool"), ("edge_row", {"src": 5, "dst": 5}, "to_itself"),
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
    ("schema_migration", {"version": "a|b"}, "key_form"),
    ("row_time", {"elsewhere": 2}, "elsewhere IN (0, 1)"),
)


def shape(conn: sqlite3.Connection, table: str) -> dict[str, Any]:
    """What SQLite tells about a table. Of the text of the statements only the count of its CHECKs is read."""
    indexes = set()
    for _, name, unique, origin, partial in conn.execute(f'PRAGMA index_list("{table}")').fetchall():
        keyed = tuple((column, down, order) for _, _, column, down, order, key in conn.execute(f'PRAGMA index_xinfo("{name}")') if key)
        indexes.add((name if origin == "c" else origin, unique, partial, keyed))
    (sql,) = conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()
    return {
        "columns": conn.execute(f'PRAGMA table_xinfo("{table}")').fetchall(),
        "foreign keys": {row[2:] for row in conn.execute(f'PRAGMA foreign_key_list("{table}")')},
        "indexes": indexes,
        "without rowid, strict": conn.execute(f'PRAGMA table_list("{table}")').fetchone()[4:],
        "checks": sql.count("CHECK ("),
    }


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
    finally:
        conn.rollback()
    return ""


class TestModels(unittest.TestCase):
    def setUp(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        vocabularies = [s for s in DDL if s.startswith("CREATE TABLE vocab_")]
        self.today = sqlite3.connect(folder / "today")
        self.addCleanup(self.today.close)
        for statement in DDL:
            self.today.execute(statement)
        first = sqlite3.connect(folder / "new")
        for statement in vocabularies:  # made from a pack by the build, not by a model
            first.execute(statement)
        first.commit()
        first.close()
        db, every = pw.SqliteDatabase(folder / "new"), [ITEM, *MODELS.values()]
        with db.bind_ctx(every, bind_refs=False, bind_backrefs=False):
            db.create_tables(every)
        db.close()
        self.new = sqlite3.connect(folder / "new")  # opened afterwards: a PRAGMA does not reread a schema that changed
        self.addCleanup(self.new.close)

    def triggers(self, conn: sqlite3.Connection) -> set[str]:
        return {name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}

    def test_the_tables_are_those_of_today(self) -> None:
        self.assertEqual(len(STORED), 15)
        for table in STORED:
            with self.subTest(table=table):
                self.assertEqual(shape(self.new, table), shape(self.today, table))

    def test_the_triggers_are_not_made_by_the_models(self) -> None:
        self.assertEqual(self.triggers(self.new), set())
        found = {n for n in self.triggers(self.today) if not n.startswith("trg_node_attrs_")}
        self.assertEqual(found | {"trg_edge_pair_insert", "trg_edge_pair_update"}, TRIGGERS)  # this pack joins no types

    def test_a_wrong_row_is_refused_by_both(self) -> None:
        for name in self.triggers(self.today):
            self.today.execute(f'DROP TRIGGER "{name}"')  # the rules of the tables alone
        self.today.commit()
        for table in STORED:
            for conn in (self.today, self.new):
                with self.subTest(table=table, new=conn is self.new):
                    self.assertEqual(put(conn, table, right_row(conn, table)), "")
        for table, wrong, rule in WRONG:
            for conn in (self.today, self.new):
                with self.subTest(table=table, wrong=wrong, new=conn is self.new):
                    self.assertEqual(put(conn, table, {**right_row(conn, table), **wrong}), f"CHECK constraint failed: {rule}")
        for table in STORED:
            with self.subTest(table=table):
                self.assertEqual(len({rule for t, _, rule in WRONG if t == table}), shape(self.new, table)["checks"])

    def test_the_indexes_of_passages_serve_the_same_questions(self) -> None:
        for where, index in (("source = 1 AND json_extract(locator_json, '$.doc_id') = 'd'", "chunk_by_doc"), ("parent = 1", "chunk_by_parent")):
            for conn in (self.today, self.new):
                with self.subTest(index=index, new=conn is self.new):
                    plan = conn.execute(f"EXPLAIN QUERY PLAN SELECT text FROM chunk_row WHERE {where}").fetchall()
                    self.assertIn(index, plan[0][3])

    def test_the_tables_of_the_files_alone(self) -> None:
        for table in ONLY_IN_FILES:
            columns, key = SIDE_SPECS[table]
            with self.subTest(table=table):
                found = shape(self.new, table)
                self.assertEqual([c[1] for c in found["columns"]], ["uid", *columns])
                self.assertEqual(found["indexes"], {("u", 1, 0, tuple((c, 0, "BINARY") for c in key))})
                self.assertEqual(found["without rowid, strict"], (0, 1))


class TestWhereThePeeweeIs(unittest.TestCase):
    def test_only_the_store_imports_it(self) -> None:
        for layer, module in (("domain", "x.py"), ("ports", "x.py"), ("application", "x.py"), ("scripts", "x.py"), ("adapters", "fs.py")):
            for line in ("import peewee", "from playhouse.sqlite_ext import JSONField"):
                with self.subTest(module=module, line=line):
                    self.assertTrue(check_module_imports(layer, module, line))
        self.assertEqual(check_module_imports("adapters", "store/x.py", "import peewee"), [])

    def test_a_question_does_not_load_it(self) -> None:
        code = "import sys, scripts.answer; print([m for m in ('scripts.answer', 'peewee') if m in sys.modules])"
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "['scripts.answer']"), done.stderr)


if __name__ == "__main__":
    unittest.main()
