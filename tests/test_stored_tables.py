"""In SQLite every stored row has its number as key, and every reference is the number of a row that has to exist."""

from __future__ import annotations

import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.domain import tsid  # noqa: E402
from kagkit.domain.model import TABLE_ORDER, TABLE_SPECS  # noqa: E402
from kagkit.domain.row_uids import first_key, key_of  # noqa: E402
from kagkit.domain.stored_tables import REFERENCES, numbers_for  # noqa: E402
from kagkit.adapters.store.tables import CORE_TABLES, generate_sqlite_ddl  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
STORED = {t: f"{t}_row" if t in REFERENCES else t for t in TABLE_ORDER}


class StoredTables(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.conn.execute("PRAGMA foreign_keys = ON")
        for statement in (*(s for s in generate_sqlite_ddl(PACK) if s.startswith("CREATE TABLE vocab_")), *CORE_TABLES):
            self.conn.execute(statement)
        self.conn.execute("INSERT INTO vocab_evidence_kind VALUES ('git', 'git', '{}')")

    def test_no_table_of_stored_rows_is_without_its_number(self) -> None:
        conn = self.conn
        for name in (*STORED.values(), "item", "row_time"):
            with self.subTest(name):
                columns = conn.execute(f"PRAGMA table_info({name})").fetchall()
                self.assertEqual([(c[1], c[2]) for c in columns if c[5]], [("uid", "INTEGER")])
                self.assertEqual(conn.execute("SELECT strict FROM pragma_table_list WHERE name = ?", (name,)).fetchone()[0], 1)
        for table in TABLE_ORDER:  # by its own name each table shows the columns of the files, and the number
            self.assertEqual({c[1] for c in conn.execute(f"PRAGMA table_info({table})")}, {"uid", *TABLE_SPECS[table][0]}, table)

    def test_every_natural_key_is_unique_and_every_reference_is_a_foreign_key_with_an_index(self) -> None:
        conn = self.conn
        for table, stored in STORED.items():
            unique = [i[1] for i in conn.execute(f"PRAGMA index_list({stored})") if i[2] and i[3] == "u"]
            columns = [tuple(c[2] for c in conn.execute(f"PRAGMA index_info({name})")) for name in unique]
            refers = REFERENCES.get(table, {})
            self.assertIn(tuple(refers[c][1] if c in refers else c for c in TABLE_SPECS[table][1]), columns, table)
            keys = {f[3]: f[2] for f in conn.execute(f"PRAGMA foreign_key_list({stored})")}
            for to, column in refers.values():
                self.assertEqual(keys[column], STORED.get(to, to), f"{table}.{column}")
                plan = " ".join(r[3] for r in conn.execute(f"EXPLAIN QUERY PLAN SELECT 1 FROM {stored} WHERE {column} = 1"))
                self.assertRegex(plan, r"SEARCH .* USING .*INDEX", f"{table}.{column}")

    def test_a_row_stands_in_item_as_long_as_it_is_there(self) -> None:
        self.conn.execute("INSERT INTO source (uid, name, kind, location, settings_json) VALUES (5, 'app', 'git', '.', '{}')")
        self.conn.execute("INSERT INTO row_time (uid, created_at, elsewhere) VALUES (5, '2026-01-01T00:00:00+00:00', 0)")
        self.assertEqual(self.conn.execute("SELECT uid, row_key FROM item").fetchall(), [(5, "source:app")])
        self.conn.execute("DELETE FROM source WHERE uid = 5")
        self.assertEqual([self.conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("item", "row_time")], [0, 0])

    def test_a_reference_to_nothing_is_refused(self) -> None:
        for sql in ("INSERT INTO row_time (uid, elsewhere) VALUES (9, 0)",
                    "INSERT INTO evidence_row (item, seq, kind, source, locator_json, anchor_json) VALUES (9, 1, 'git', 9, '{}', '{}')"):
            with self.subTest(sql), self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
                self.conn.execute(sql)

    def test_a_row_without_a_stored_number_gets_the_first_free_one_of_its_key(self) -> None:
        rows = SqlDumpCodec().read(str(ROOT / "examples" / "shop" / "kb" / "dumps"))
        node, other = rows.table("node")[:2]
        made = tsid.from_key("node", first_key("node", other))
        found = numbers_for(rows, {key_of("node", node): 7, ("node", ("not there",)): made})
        self.assertEqual(found[key_of("node", node)], 7)
        self.assertEqual(found[key_of("node", other)], tsid.from_key("node", first_key("node", other), 1))
        self.assertEqual(len(set(found.values())), sum(len(rows.table(t)) for t in TABLE_ORDER))


if __name__ == "__main__":
    unittest.main()
