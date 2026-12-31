"""The living database holds the links to other wikis and what it knows of the files; a copy of it holds the wiki alone."""

from __future__ import annotations

import json
import random
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.clock import SystemClock  # noqa: E402
from gungye_wiki.adapters.store import living  # noqa: E402
from gungye_wiki.adapters.store.file_tables import FILE_TABLES, GONE, TIME_LINE, DumpFile  # noqa: E402
from gungye_wiki.adapters.store.following import FollowingStore  # noqa: E402
from gungye_wiki.adapters.store.living import LivingDatabase, rows_in  # noqa: E402
from gungye_wiki.adapters.store.models import MODELS  # noqa: E402
from gungye_wiki.adapters.store.rows import Writing, add, note  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.domain.disclosure import Peer, leave_out  # noqa: E402
from gungye_wiki.domain.links import link_rows, without_links  # noqa: E402
from gungye_wiki.domain.model import TABLE_ORDER, Rows  # noqa: E402
from gungye_wiki.domain.peer_items import PeerItem, PeerReading  # noqa: E402
from gungye_wiki.domain.record_date import all_times  # noqa: E402
from tests.living_codec import LivingCodec, plant_rows  # noqa: E402
from tests.test_living_database import PACK, parts_of  # noqa: E402
from tests.test_sync_of_rows import told  # noqa: E402

NAMES = {model._meta.table_name for model in FILE_TABLES}
THEN = "2026-01-31T09:30:00Z"


def linked(rows: Rows, node: str, item: str, label: str) -> None:
    """A link from this node to an item of another wiki that calls it `label`."""
    other = PeerItem(id=item, type="rule", label=label, summary="", attrs_json="{}", claimed="heuristic", doubt="", refuted=False, sha256="aa")
    for table, made in link_rows(node, "ext.refers_to", PeerReading(Peer("zqpartnerwiki", "id1", "public"), {item: other}), other).items():
        for row in made:
            rows.upsert(table, row)


class FileTablesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb, self.cache = self.home / "kb", self.home / "cache"
        shutil.copytree(ROOT / "examples" / "shop" / "kb", self.kb, ignore=tests.AS_IN_GIT)
        (self.kb / "kb.db").unlink(missing_ok=True)
        self.files = str(self.kb / "dumps")
        self.database = LivingDatabase(self.cache, PACK)
        self.codec = LivingCodec(self.cache)

    def write(self, change, planted: bool = False) -> Rows:
        rows = self.codec.load(self.files).rows
        change(rows)
        if planted:
            plant_rows(self.files, rows)
        else:
            self.codec.write(self.files, rows)
        return self.codec.load(self.files).rows

    def build(self, store: SqliteStore | None = None):
        return build_kb(self.codec, store or FollowingStore(str(self.kb / "kb.db"), lambda: self.cache), SystemClock(), self.files, PACK)

    def held(self) -> Rows:
        with self.database.reading() as conn:
            return rows_in(conn)[0]

    def test_links_stand_in_the_database_and_in_no_copy(self) -> None:
        r = random.Random(5)
        marks = {"zq" + "".join(r.choice("bcdfghjklmnpqrstvwxz") for _ in range(14)) for _ in range(400)}
        own = self.codec.load(self.files).rows.table("node")
        some = sorted(marks)

        def change(rows: Rows) -> None:
            for at, mark in enumerate(some):
                linked(rows, own[at % len(own)]["id"], f"{mark}x", mark)
            linked(rows, own[0]["id"], "same", own[1]["label"])  # it is found by the words of a row of this wiki
            linked(rows, own[1]["id"], "text", "zqhasnotext")

        rows = self.write(change)
        self.assertEqual({t: self.held().table(t) for t in TABLE_ORDER}, {t: rows.table(t) for t in TABLE_ORDER})
        self.assertEqual(len(rows.table("node")) - len(without_links(rows).table("node")), 402)
        self.assertTrue(self.build().ok)
        place = self.kb / "kb.db"
        plain = SqliteStore(str(self.home / "anew" / "kb.db"))
        self.assertTrue(self.build(plain).ok)
        self.assertEqual(told(place), told(plain.db_path), "what a build from nothing makes of the wiki alone")
        self.assertTrue(living.sound(place))
        self.assertGreater(parts_of(self.database.path.read_bytes(), marks), 0)
        for path in (place, plain.db_path):
            data = path.read_bytes().lower()
            self.assertEqual((parts_of(data, marks), b"zqpartnerwiki" in data, b"ext.kb.zq" in data), (0, False, False))
        self.assertEqual(sorted(p.name for p in self.kb.iterdir() if p.name.startswith("kb.db")), ["kb.db"])

    def test_a_link_goes_and_comes_like_any_row(self) -> None:
        name = self.codec.load(self.files).rows.table("node")[0]["id"]
        self.write(lambda rows: linked(rows, name, "one", "one"))
        rows = self.write(lambda rows: linked(rows, name, "two", "two"))
        self.assertEqual(self.held().table("edge"), rows.table("edge"))
        with self.database.reading() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM node WHERE type = 'ext.item'").fetchone()[0], 2)

    def test_a_link_that_breaks_a_rule_is_named(self) -> None:
        """A build gave SQLite no links before; a wiki can hold one that no gateway would write."""
        name = self.codec.load(self.files).rows.table("node")[0]["id"]

        def broken(rows: Rows) -> None:
            linked(rows, name, "one", "one")
            edge = next(e for e in rows.table("edge") if e["rel"] == "ext.refers_to")
            rows.upsert("edge", {**edge, "confidence": "tool-checked"})

        self.write(broken, planted=True)
        found = self.build()
        self.assertFalse(found.ok)
        self.assertEqual(len(found.errors), 1, found.errors)
        self.assertIn(f"Relation {name} -> ext.refers_to -> ext.kb.zqpartnerwiki/one: ", found.errors[0])
        self.assertIn("tool-checked", found.errors[0])
        # The fault is an old one: other rows can be written, and the write that takes the link out repairs it.
        self.write(lambda rows: linked(rows, name, "two", "two"))
        self.assertFalse(self.build().ok)

        def repaired(rows: Rows) -> None:
            key = (name, "ext.refers_to", "ext.kb.zqpartnerwiki/one")
            left = leave_out(rows, [("edge", key)])
            for table in TABLE_ORDER:
                rows.set_table(table, left.table(table))

        self.write(repaired)
        self.assertTrue(self.build().ok)

    def test_what_is_known_of_the_files_is_in_no_copy(self) -> None:
        self.assertTrue(self.build().ok)
        names = "SELECT name FROM sqlite_schema WHERE type = 'table'"
        with closing(sqlite3.connect(self.database.path, isolation_level=None)) as conn:
            self.assertLessEqual(NAMES, {name for (name,) in conn.execute(names)})
            db = Writing(conn)
            with db.atomic():
                for n in range(300):  # more than one page
                    add(db, GONE, [(n, f"node:zqdeletedrow{n}", 1, THEN, None, None, None, None, None)])
                    add(db, TIME_LINE, [(f"node:zqdeletedrow{n}", THEN, None, None)] * 2)
                    add(db, MODELS["note"], [(n + 1, "stale", f"zqdeletedrow{n}", "changed", THEN)])
                add(db, DumpFile, [("zqdeletedrow", 1, 1, 1, "1", "x", 1)])
                note(db, {living.SAME: "1"})
                living.put_sum(conn)
        place = self.home / "copy.db"
        self.assertTrue(self.database.copy_to(place))
        self.assertTrue(living.sound(place))
        self.assertIn(b"zqdeletedrow", self._whole())
        self.assertNotIn(b"zqdeletedrow", place.read_bytes())
        with closing(sqlite3.connect(place)) as copy:
            self.assertFalse(NAMES & {name for (name,) in copy.execute(names)})
            self.assertEqual(copy.execute("SELECT * FROM build_info WHERE key = ?", (living.SAME,)).fetchall(), [])

    def _whole(self) -> bytes:
        with self.database.reading() as conn:
            return conn.serialize()

    def test_the_texts_of_deleted_rows_have_no_column(self) -> None:
        self.assertEqual(GONE._meta.sorted_field_names, [
            "uid", "row_key", "n", "deleted_at", "restored_at", "moved_at", "purged_at", "created_at", "updated_at"])
        self.assertEqual(TIME_LINE._meta.sorted_field_names, ["row_key", "created_at", "updated_at", "said"])

    def test_a_write_that_does_not_compare_the_lines_says_nothing_of_them(self) -> None:
        self.assertTrue(self.build().ok)
        with closing(sqlite3.connect(self.database.path, isolation_level=None)) as conn:
            db = Writing(conn)
            with db.atomic():
                note(db, {living.SAME: "1"})
                living.put_sum(conn)
        state = self.codec.load(self.files)
        self.database.bring_up("x", lambda: (state.rows, "x", state.uids, all_times(state.rows, state.times)))
        with self.database.reading() as conn:
            self.assertEqual(conn.execute("SELECT * FROM build_info WHERE key = ?", (living.SAME,)).fetchall(), [])

    def test_a_damaged_database_gives_no_copy_that_looks_whole(self) -> None:
        self.assertTrue(self.build().ok)
        with closing(sqlite3.connect(self.database.path)) as conn:
            conn.execute("UPDATE build_info SET value = value || 'x' WHERE key = 'pack'")  # by somebody else: the sum stays
            conn.commit()
        place = self.home / "copy.db"
        self.assertTrue(self.database.copy_to(place))
        self.assertFalse(living.unharmed(place))

    def test_the_rows_of_links_are_seen_by_no_statement_of_a_caller(self) -> None:
        name = self.codec.load(self.files).rows.table("node")[0]["id"]
        self.write(lambda rows: linked(rows, name, "one", "one"))
        self.assertTrue(self.build().ok)
        store = SqliteStore(str(self.kb / "kb.db"))
        for table in ("node", "edge", "evidence", "source", "item", "node_attr", "node_name", "row_time"):
            with self.subTest(table):
                self.assertEqual(store.select_ids(f"SELECT json_array({', '.join(self._columns(table))}) AS a FROM {table} WHERE a LIKE '%ext.%'", 9), [])
        self.assertEqual(json.loads(store.select_ids("SELECT json_group_array(type) FROM (SELECT DISTINCT type FROM node WHERE type LIKE 'ext%')", 1)[0]), [])

    def _columns(self, table: str) -> list[str]:
        with closing(sqlite3.connect(self.kb / "kb.db")) as conn:
            return [f'"{name}"' for (name,) in conn.execute("SELECT name FROM pragma_table_info(?)", (table,))]


if __name__ == "__main__":
    unittest.main()
