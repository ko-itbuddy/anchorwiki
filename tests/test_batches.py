"""Rows go into the tables and out of them in batches, and what SQLite refuses is refused in each of them. All values are invented."""

from __future__ import annotations

import ast
import logging
import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.built_tables import BUILD_INFO, CHUNK_FTS, WORD_PAIR  # noqa: E402
from kagkit.adapters.store.models import MODELS  # noqa: E402
from kagkit.adapters.store.rows import Writing, add, batch, forget, put, take, take_lines  # noqa: E402
from kagkit.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
# One row at a time, a row replaced by another, a rule passed over, a savepoint beside many rows, a model that belongs to one database.
NOT_HERE = {"create", "save", "delete_instance", "replace_many", "on_conflict_replace", "on_conflict_ignore", "savepoint", "bind", "bind_ctx"}


class Batches(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = self.enterContext(closing(sqlite3.connect(":memory:", isolation_level=None)))
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.db = Writing(self.conn)
        SqliteStore(":memory:").put_rows(self.db, Rows.empty(), PACK, {})

    def count(self, table: str) -> int:
        return self.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def node(self, uid: int, **other: object) -> list[object]:
        row = {"uid": uid, "id": f"fn.a::f{uid}", "type": "function", "label": "f", "summary": "", "attrs_json": '{"path": "a.py", "symbol": "f"}', "origin": "agent", "confidence": "heuristic"}
        return list({**row, **other}.values())

    def test_every_size_goes_in_and_out(self) -> None:
        for size in (0, 1, 1000, 1001):
            with self.subTest(size=size):
                lines = [(f"p{n}", n) for n in range(size)]
                add(self.db, WORD_PAIR, lines)
                self.assertEqual(self.conn.execute("SELECT pair, no FROM word_pair ORDER BY no").fetchall(), lines)
                take_lines(self.db, WORD_PAIR, lines)
                self.assertEqual(self.count("word_pair"), 0)
                put(self.db, BUILD_INFO, [(f"k{n}", "1") for n in range(size)])
                self.assertEqual(self.count("build_info"), size)
                take(self.db, BUILD_INFO, [f"k{n}" for n in range(size)])
                self.assertEqual(self.count("build_info"), 0)

    def test_an_sqlite_for_few_values_takes_smaller_batches(self) -> None:
        self.conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 7)
        self.assertEqual((batch(self.db, 2), batch(self.db, 9)), (3, 1))
        add(self.db, WORD_PAIR, [(f"p{n}", n) for n in range(10)])
        self.assertEqual(self.count("word_pair"), 10)
        texts = [(n, f"title{n}", "body") for n in range(1, 6)]
        add(self.db, CHUNK_FTS, texts)
        forget(self.db, CHUNK_FTS, texts[1:])  # it needs one value more for each line
        self.assertEqual(self.conn.execute("SELECT rowid FROM chunk_fts WHERE chunk_fts MATCH 'body'").fetchall(), [(1,)])

    def test_a_row_that_says_the_same_is_not_written(self) -> None:
        put(self.db, MODELS["node"], [self.node(1), self.node(2)])
        before = self.conn.total_changes
        put(self.db, MODELS["node"], [self.node(1), self.node(2)])
        self.assertEqual(self.conn.total_changes, before)
        put(self.db, MODELS["node"], [self.node(1), self.node(2, label="other")])
        self.assertEqual(self.conn.total_changes, before + 1)

    def test_a_former_name_that_breaks_a_rule_is_refused(self) -> None:
        """Every column of it is key, so there is nothing to update: OR IGNORE would pass over the row without a word."""
        add(self.db, MODELS["node"], [self.node(1)])
        put(self.db, MODELS["former_name"], [(5, "old", 1)])
        put(self.db, MODELS["former_name"], [(5, "old", 1)])
        for line in ((6, None, 1), (6, "older", None), (6, "older", 99), (6, "old", 1)):
            with self.subTest(line=line), self.assertRaises(sqlite3.IntegrityError):
                put(self.db, MODELS["former_name"], [line])
        self.assertEqual(self.conn.execute("SELECT * FROM former_name").fetchall(), [(5, "old", "fn.a::f1")])

    def test_what_is_refused_keeps_the_words_and_the_name_of_sqlite(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError) as told:
            add(self.db, MODELS["node"], [self.node(1), self.node(2, attrs_json="{")])
        self.assertEqual((str(told.exception), told.exception.sqlite_errorname), ("CHECK constraint failed: attrs_json", "SQLITE_CONSTRAINT_CHECK"))
        self.assertEqual(self.count("node"), 0)  # the batch is taken back as a whole

    def test_a_value_reaches_the_table_as_it_is(self) -> None:
        """A field of Peewee makes 2 of 2.5, and the table would take it."""
        add(self.db, MODELS["source"], [(9, "code", "code", ".", None, "{}")])
        add(self.db, MODELS["node"], [self.node(1)])
        for write in (add, put):
            with self.subTest(write=write.__name__), self.assertRaisesRegex(sqlite3.IntegrityError, "cannot store REAL value in INTEGER column"):
                write(self.db, MODELS["evidence"], [(3, 1, 2.5, "code", 9, "{}", "{}")])

    def test_no_value_goes_to_a_log(self) -> None:
        with self.assertNoLogs("peewee", logging.DEBUG):
            put(self.db, MODELS["node"], [self.node(1, label="private")])
            take(self.db, MODELS["node"], [1])

    def test_the_store_leaves_these_alone(self) -> None:
        found = [
            f"{path.name}:{part.lineno} {part.func.attr}" for path in sorted((ROOT / "kagkit" / "adapters" / "store").glob("*.py"))
            for part in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(part, ast.Call) and isinstance(part.func, ast.Attribute) and part.func.attr in NOT_HERE]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
