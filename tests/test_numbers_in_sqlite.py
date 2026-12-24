"""A store keeps every row under its number and gives everything back by its name."""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from kagkit.domain import tsid  # noqa: E402
from kagkit.domain.model import TABLE_ORDER, TABLE_SPECS, Rows  # noqa: E402
from kagkit.domain.record_date import RowTimes  # noqa: E402
from kagkit.domain.row_hash import row_key_for_row  # noqa: E402
from kagkit.domain.row_time import TIMED_TABLES  # noqa: E402
from kagkit.domain.row_uids import first_key, key_of  # noqa: E402

SHOP = ROOT / "examples" / "shop" / "kb" / "dumps"
PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))


def plain(rows: Rows, table: str) -> list[str]:
    return sorted(json.dumps([row[c] for c in TABLE_SPECS[table][0]], ensure_ascii=False) for row in rows.table(table))


class NumbersInSqlite(unittest.TestCase):
    def setUp(self) -> None:
        self.rows = SqlDumpCodec().read(str(SHOP))
        self.place = Path(self.enterContext(tempfile.TemporaryDirectory())) / "kb.db"
        self.store = SqliteStore(str(self.place))

    def ready(self, **more) -> sqlite3.Connection:
        self.store.rebuild(self.rows, PACK, "x", **more)
        conn = self.enterContext(closing(sqlite3.connect(self.place)))
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def test_the_rows_come_back_as_they_went_in(self) -> None:
        self.ready()
        back = self.store.load_all()
        for table in TABLE_ORDER:
            self.assertEqual(plain(back, table), plain(self.rows, table), table)
        self.assertEqual(self.store.integrity_check(), [])

    def test_a_row_has_the_number_it_is_stored_with(self) -> None:
        node, other = self.rows.table("node")[:2]
        conn = self.ready(uids={key_of("node", node): 7, key_of("source", self.rows.table("source")[0]): tsid.from_key("node", first_key("node", other))})
        self.assertEqual(conn.execute("SELECT uid FROM node WHERE id = ?", (node["id"],)).fetchone(), (7,))
        self.assertEqual(conn.execute("SELECT row_key FROM item WHERE uid = 7").fetchone(), (f"node:{node['id']}",))
        # The number that its key makes is taken, so the other row gets the next one.
        self.assertEqual(conn.execute("SELECT uid FROM node WHERE id = ?", (other["id"],)).fetchone(), (tsid.from_key("node", first_key("node", other), 1),))

    def test_every_row_with_a_name_stands_in_item(self) -> None:
        conn = self.ready()
        self.assertEqual({r[0] for r in conn.execute("SELECT row_key FROM item")}, {row_key_for_row(t, r) for t in TIMED_TABLES for r in self.rows.table(t)})
        uid = conn.execute("SELECT uid FROM edge LIMIT 1").fetchone()[0]
        conn.execute("DELETE FROM evidence_row WHERE item = ?", (uid,))
        conn.execute("DROP TRIGGER trg_review_no_delete")
        conn.execute("DELETE FROM review_row WHERE item = ?", (uid,))
        conn.execute("DELETE FROM edge_row WHERE uid = ?", (uid,))
        self.assertIsNone(conn.execute("SELECT 1 FROM item WHERE uid = ?", (uid,)).fetchone())

    def test_the_times_of_a_row_lie_under_its_number(self) -> None:
        key = row_key_for_row("node", self.rows.table("node")[0])
        conn = self.ready(dates=RowTimes("2026-01-01", {key: ["2026-02-03T04:05:06+00:00", None, True], "node:not there": [None, None, False]}))
        self.assertEqual(conn.execute("SELECT i.row_key, t.created_at, t.updated_at, t.elsewhere FROM row_time t JOIN item i USING (uid)").fetchall(),
                         [(key, "2026-02-03T04:05:06+00:00", None, 1)])
        found = self.store.row_times([key, "node:other"])
        self.assertEqual((found.since, dict(found.rows)), ("2026-01-01", {key: ["2026-02-03T04:05:06+00:00", None, True]}))

    def test_a_select_of_a_caller_reads_names(self) -> None:
        self.ready()
        edge = self.rows.table("edge")[0]
        for sql in (
            f"SELECT src FROM edge WHERE rel = '{edge['rel']}' AND dst = '{edge['dst']}'",
            f"SELECT n.id FROM node n JOIN edge e ON e.src = n.id WHERE e.dst = '{edge['dst']}'",
            f"SELECT k.id FROM node_fts_key k JOIN node_fts f ON f.rowid = k.docid WHERE k.id = '{edge['src']}'",
        ):
            self.assertIn(edge["src"], self.store.select_ids(sql, 100), sql)

    def test_a_reference_to_nothing_is_refused(self) -> None:
        for table, change in (("edge", {"dst": "fn.none"}), ("evidence", {"row_key": "node:none"}), ("review", {"row_key": "node:none"}), ("evidence", {"source": "none"})):
            rows = self.rows.copy()
            rows.set_table(table, [dict(self.rows.table(table)[0], **change), *self.rows.table(table)[1:]])
            with self.subTest(table, **change), self.assertRaises(sqlite3.IntegrityError):
                SqliteStore(str(self.place.with_name("other.db"))).rebuild(rows, PACK, "x")


if __name__ == "__main__":
    unittest.main()
