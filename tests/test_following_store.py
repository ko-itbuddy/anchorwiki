"""`kb.db` made by taking in what differs is the file that a build from nothing makes."""

from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.adapters.cache.view_cache import FolderViewCache  # noqa: E402
from kagkit.adapters.clock import SystemClock  # noqa: E402
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.following import FollowingStore  # noqa: E402
from kagkit.adapters.store.living import LivingDatabase, holds_only  # noqa: E402
from kagkit.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from kagkit.application.build_uc import build_kb  # noqa: E402
from kagkit.domain.derived import compute_fingerprint  # noqa: E402
from tests.test_living_database import node  # noqa: E402
from tests.test_sync_of_rows import told  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))


class Following(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb = self.home / "kb"
        shutil.copytree(ROOT / "examples" / "shop" / "kb", self.kb)
        (self.kb / "kb.db").unlink(missing_ok=True)
        self.codec = SqlDumpCodec()
        self.cache = FolderViewCache(self.home / "cache" / "views", self.kb, self.kb)
        self.store = FollowingStore(str(self.kb / "kb.db"), self.cache.rows_folder)

    def build(self, store: SqliteStore, **more):
        return build_kb(self.codec, store, SystemClock(), str(self.kb / "dumps"), PACK, **more)

    def add(self, name: str) -> None:
        rows = self.codec.load(str(self.kb / "dumps")).rows
        rows.upsert("node", node(name))
        self.codec.write(str(self.kb / "dumps"), rows)

    def same_as_anew(self) -> None:
        plain = SqliteStore(str(self.home / "anew" / "kb.db"))
        self.assertTrue(self.build(plain).ok)
        self.assertEqual(told(self.kb / "kb.db"), told(plain.db_path))
        with closing(sqlite3.connect(self.kb / "kb.db")) as a, closing(sqlite3.connect(plain.db_path)) as b:
            ask = "SELECT key, value FROM build_info WHERE key <> 'made_by' ORDER BY key"
            self.assertEqual(a.execute(ask).fetchall(), b.execute(ask).fetchall())
        plain.db_path.unlink()

    def test_a_second_build_takes_in_the_difference(self) -> None:
        self.assertTrue(self.build(self.store).ok)
        self.same_as_anew()
        self.add("fn.new::a")
        with mock.patch.object(SqliteStore, "fill", side_effect=AssertionError("filled anew")):
            result = self.build(self.store)
        self.assertEqual((result.ok, result.warning), (True, None))
        self.same_as_anew()
        self.assertEqual(sorted(p.name for p in self.kb.glob("kb.db*")), ["kb.db"])

    def test_rows_written_past_the_files_stop_it(self) -> None:
        self.build(self.store)
        with closing(sqlite3.connect(self.kb / "kb.db")) as conn:
            conn.execute("UPDATE node SET label = 'by hand'")
            conn.commit()
        self.add("fn.new::a")
        result = self.build(self.store)
        self.assertFalse(result.ok)
        self.assertIn("changed after it was built", result.errors[0])
        self.assertTrue(self.build(self.store, discard_db_changes=True).ok)
        self.same_as_anew()

    def test_without_a_place_it_is_made_anew(self) -> None:
        store = FollowingStore(str(self.kb / "kb.db"), lambda: None)
        self.assertTrue(self.build(store).ok)
        self.same_as_anew()
        self.assertFalse((self.home / "cache").exists())

    def test_a_text_that_was_deleted_is_in_no_file(self) -> None:
        rows = self.codec.load(str(self.kb / "dumps")).rows
        had = [dict(n) for n in rows.table("node")]
        rows.upsert("node", {**node("fn.new::a"), "label": "qzxwvut", "summary": "about qzxwvut"})
        self.codec.write(str(self.kb / "dumps"), rows)
        self.build(self.store)
        with mock.patch.object(SqliteStore, "fill", side_effect=AssertionError("filled anew")):
            rows.set_table("node", had)
            self.codec.write(str(self.kb / "dumps"), rows)
            state = compute_fingerprint(PACK.raw_fingerprint, self.codec.fingerprint(str(self.kb / "dumps")))
            folder = self.cache.rows_folder()
            self.assertFalse(holds_only(folder, state), "it still has the state before")
            self.build(self.store)
        (self.cache.kept / "a-view").mkdir()
        self.assertTrue(self.cache.forget(state))
        self.assertEqual(sorted(p.name for p in self.cache.kept.iterdir() if p.is_dir()), [".rows"])
        for place in [self.kb / "kb.db", *(p for p in folder.rglob("*") if p.is_file())]:
            self.assertNotIn(b"zxwvut", place.read_bytes(), place.name)

    def test_the_living_database_goes_with_the_other_copies(self) -> None:
        self.build(self.store)
        self.assertTrue(LivingDatabase(self.cache.rows_folder(), PACK).path.is_file())
        self.assertIsNone(self.cache.last())
        self.assertTrue(self.cache.forget())
        self.assertFalse(self.cache.kept.exists())


if __name__ == "__main__":
    unittest.main()
