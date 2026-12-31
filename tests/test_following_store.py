"""`kb.db` made by taking in what differs is the file that a build from nothing makes."""

from __future__ import annotations

import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from gungye_wiki.adapters.cache.view_cache import FolderViewCache  # noqa: E402
from gungye_wiki.adapters.clock import SystemClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.following import FollowingStore  # noqa: E402
from gungye_wiki.adapters.store.living import LivingDatabase, holds_only  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.domain.derived import compute_fingerprint  # noqa: E402
from scripts._copies import clear_copies  # noqa: E402
from tests.test_living_database import node  # noqa: E402
from tests.test_sync_of_rows import told  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
# A build that is ended where it would put a file in the place of another: `which` time, with or without a living database.
ENDED_BUILD = """
import os, signal, sys
from pathlib import Path
import tests
from gungye_wiki.adapters.cache.view_cache import FolderViewCache
from gungye_wiki.adapters.clock import SystemClock
from tests.living_codec import WikiCodec
from gungye_wiki.adapters.store.following import FollowingStore
from gungye_wiki.adapters.store.sqlite_store import SqliteStore
from gungye_wiki.application.build_uc import build_kb
from tests.test_following_store import PACK

kb, cache, which, left = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], [int(sys.argv[4])]
moved = Path.replace

def replace(self, target):
    if self.name.startswith("kb.db"):
        left[0] -= 1
        if not left[0]:
            os.kill(os.getpid(), signal.SIGKILL)
    return moved(self, target)

Path.replace = replace
store = FollowingStore(str(kb / "kb.db"), FolderViewCache(cache / "views", kb, kb).rows_folder) if which == "following" else SqliteStore(str(kb / "kb.db"))
build_kb(WikiCodec(), store, SystemClock(), str(kb / "dumps"), PACK)
"""


class Following(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb = self.home / "kb"
        shutil.copytree(ROOT / "examples" / "shop" / "kb", self.kb, ignore=tests.AS_IN_GIT)
        (self.kb / "kb.db").unlink(missing_ok=True)
        self.codec = WikiCodec()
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
        rows.set_table("node", had)
        self.codec.write(str(self.kb / "dumps"), rows)
        state = compute_fingerprint(PACK.raw_fingerprint, self.codec.fingerprint(str(self.kb / "dumps")))
        folder = self.cache.rows_folder()
        self.assertFalse(holds_only(folder, state), "it still has the state before")
        with mock.patch.object(SqliteStore, "fill", side_effect=AssertionError("filled anew")):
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

    def test_a_damaged_living_database_does_not_become_kb_db(self) -> None:
        self.assertTrue(self.build(self.store).ok)
        living_db = self.cache.rows_folder() / "rows-2.db"
        was, now = "출고 전".encode(), "입고 후".encode()
        data = living_db.read_bytes()
        self.assertIn(was, data)

        def other_text() -> None:
            living_db.write_bytes(data.replace(was, now))

        def other_page() -> None:
            with closing(sqlite3.connect(living_db)) as conn:
                size = conn.execute("PRAGMA page_size").fetchone()[0]
                root = conn.execute("SELECT rootpage FROM sqlite_schema WHERE name = 'node'").fetchone()[0]
            held = living_db.read_bytes()
            living_db.write_bytes(held[:(root - 1) * size] + b"\xee" * size + held[root * size:])

        for damage in (other_text, other_page):
            with self.subTest(damage.__name__):
                damage()
                self.assertTrue(self.build(self.store).ok)
                with closing(sqlite3.connect(self.kb / "kb.db")) as conn:
                    self.assertEqual(conn.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                self.same_as_anew()
                self.assertNotIn(now, living_db.read_bytes())

    def test_a_build_that_drops_the_changes_of_the_database_fills_the_living_one_anew(self) -> None:
        self.assertTrue(self.build(self.store).ok)
        done, real = [], LivingDatabase.bring_up
        with mock.patch.object(LivingDatabase, "bring_up", lambda *a, **k: done.append(real(*a, **k)) or done[-1]):
            self.assertTrue(self.build(self.store).ok)
            self.assertTrue(self.build(self.store, discard_db_changes=True).ok)
        self.assertEqual(done, ["same", "whole"])
        self.same_as_anew()

    @unittest.skipUnless(hasattr(signal, "SIGKILL"), "no SIGKILL on this system")
    def test_a_build_that_is_killed_leaves_nothing_that_git_would_take(self) -> None:
        (self.kb / ".gitignore").write_text(".state/\nkb.db\nkb.db-*\n", encoding="utf-8")

        def git(*args: str) -> str:
            who = ["-c", "user.name=someone", "-c", "user.email=someone@example.com"]
            return subprocess.run(["git", "-C", str(self.kb), *who, *args], check=True, capture_output=True, text=True).stdout

        self.add("fn.new::a")
        git("init", "-q")
        git("add", "-A")
        git("commit", "-qm", "begin")
        for which, at in (("following", 1), ("following", 2), ("plain", 1)):
            with self.subTest(which=which, at=at):
                ended = subprocess.run([sys.executable, "-c", ENDED_BUILD, str(self.kb), str(self.home / "cache"), which, str(at)], cwd=ROOT, capture_output=True, text=True)
                self.assertEqual(ended.returncode, -signal.SIGKILL, ended.stderr)
                self.assertNotEqual(list(self.kb.glob("kb.db[-.]*")), [], "it was ended while a file was under way")
                self.assertEqual([line for line in git("status", "--porcelain", "--untracked-files=all").splitlines() if line.startswith("??")], [])
        self.assertTrue(self.build(self.store).ok)
        self.assertEqual(list(self.kb.glob("kb.db[-.]*")), [])

    def test_what_an_ended_build_left_goes_with_the_next_build_and_with_the_copies(self) -> None:
        left = ["kb.db-new", "kb.db-new-2.tmp", "kb.db-new-2.tmp-wal", "kb.db-tmp", "kb.db.new", "kb.db.new.1.tmp", "kb.db.new.1.tmp-shm", "kb.db.tmp"]
        stay = ["kb.db", "kb.db-legacy-1", "kb.db-recovery-1"]

        def leave() -> None:
            for name in left + stay[1:]:
                (self.kb / name).write_bytes(b"x")

        for store in (self.store, SqliteStore(str(self.kb / "kb.db"))):
            leave()
            self.assertTrue(self.build(store).ok)
            self.assertEqual(sorted(p.name for p in self.kb.glob("kb.db*")), stay)
        leave()
        ctx = SimpleNamespace(kb_dir=self.kb, codec=self.codec, pack=PACK, dump_dir=self.kb / "dumps")
        with mock.patch.dict(os.environ, {"GUNGYE_WIKI_CACHE_DIR": str(self.home / "cache"), "GUNGYE_WIKI_CONFIG_DIR": str(self.home / "config")}):
            clear_copies(ctx)
        self.assertEqual(sorted(p.name for p in self.kb.glob("kb.db*")), stay)

if __name__ == "__main__":
    unittest.main()
