"""A write is checked by SQLite before a file is touched, and both hold the same afterwards, whatever ends in between."""

from __future__ import annotations

import json
import os
import sqlite3
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.adapters.cache.view_cache import FolderViewCache  # noqa: E402
from kagkit.adapters.codec import journal  # noqa: E402
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.codec.staged import Staged  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.first import RowsFirst  # noqa: E402
from kagkit.adapters.store.living import LivingDatabase  # noqa: E402
from kagkit.adapters.store.rows import Writing  # noqa: E402
from kagkit.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from kagkit.adapters.store.sync import compare  # noqa: E402
from kagkit.domain.derived import compute_fingerprint  # noqa: E402
from kagkit.domain.faults import RowsRefused  # noqa: E402
from kagkit.domain.record_date import all_times  # noqa: E402
from scripts import record  # noqa: E402
from tests.test_living_database import node  # noqa: E402
from tests.test_peers import run  # noqa: E402
from tests.test_sync_of_rows import SHOP, told  # noqa: E402

FORMAT = "sqldump-4"  # with numbers and times
BEFORE_THE_RENAME, AFTER_THE_RENAME, BEFORE_THE_COMMIT = "before the rename", "after the rename", "before the commit"
PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))


class RowsFirstTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.files = self.home / "kb" / "dumps"
        SqlDumpCodec(FORMAT).write(str(self.files), SqlDumpCodec().read(str(SHOP)))
        self.codec = SqlDumpCodec(FORMAT, first=RowsFirst(lambda: self.home / "rows", PACK))
        self.database = LivingDatabase(self.home / "rows", PACK)
        self.add(node("fn.new::first"))

    def add(self, *nodes: dict, codec: SqlDumpCodec | None = None) -> None:
        codec = codec or self.codec
        rows = codec.load(str(self.files)).rows
        for one in nodes:
            rows.upsert("node", one)
        codec.write(str(self.files), rows)

    def bytes(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in self.files.glob("*.sql")}

    def bring_up(self) -> str:
        state = self.codec.load(str(self.files))
        wanted = compute_fingerprint(PACK.raw_fingerprint, state.fingerprint)
        return self.database.bring_up(wanted, lambda: (state.rows, wanted, state.uids, all_times(state.rows, state.times)))

    def same(self) -> None:
        """The database says what the files say, and it is what a build from nothing makes."""
        self.assertEqual(self.bring_up(), "same")
        state = self.codec.load(str(self.files))
        with self.database.reading() as conn:
            self.assertEqual(len(compare(conn, state.rows, state.uids, all_times(state.rows, state.times))), 0)
        plain = SqliteStore(str(self.home / "plain" / "x"))
        plain.rebuild(state.rows, PACK, "x", uids=state.uids, dates=all_times(state.rows, state.times), discard=True)
        self.assertEqual(told(self.database.path), told(plain.db_path))

    def test_after_a_write_nothing_is_left_to_do(self) -> None:
        self.same()
        self.add(node("fn.new::a"), node("fn.new::b"))
        self.same()

    def test_a_broken_row_is_told_and_nothing_is_written(self) -> None:
        files, rows = self.bytes(), told(self.database.path)
        with self.assertRaisesRegex(RowsRefused, "'nosuch' is no type"):
            self.add(node("fn.new::a"), {**node("fn.new::b"), "type": "nosuch"})
        self.assertEqual((self.bytes(), told(self.database.path)), (files, rows))

    def test_a_unit_tells_every_fault_of_every_row_before_anything_is_begun(self) -> None:
        files, rows = self.bytes(), told(self.database.path)
        for codec in (self.codec, Staged(self.codec, str(self.files))):
            with self.subTest(codec=type(codec).__name__), mock.patch.object(LivingDatabase, "take") as take, \
                    mock.patch.object(SqlDumpCodec, "write") as write, self.assertRaises(RowsRefused) as refused, codec.change(str(self.files)) as unit:
                all_rows = unit.everything()
                all_rows.upsert("node", {**node("fn.new::a|b"), "origin": "guess"})
                all_rows.upsert("concept", {**all_rows.table("concept")[0], "key": "new.concept", "confidence": "sure"})
                unit.become(all_rows)
                unit.keep()
            take.assert_not_called()
            write.assert_not_called()
            self.assertEqual(len(refused.exception.faults), 3)
            for said in ("fn.new::a|b", "'guess'", "new.concept: 'sure' is no confidence"):
                self.assertIn(said, "\n".join(refused.exception.faults))
            self.assertEqual((self.bytes(), told(self.database.path)), (files, rows))

    def test_a_unit_looks_at_new_and_changed_rows_alone(self) -> None:
        self.add({**node("fn.old::a"), "type": "oldfault"}, codec=SqlDumpCodec(FORMAT))
        with self.codec.change(str(self.files)) as unit:
            unit.put("node", [node("fn.new::a")])
            self.assertEqual(unit.keep(), ())
        self.assertIn(b"fn.new::a", self.bytes()["node.sql"])

    def test_only_a_unit_that_changes_a_row_loads_pydantic(self) -> None:
        code = (
            "import sys\nfrom pathlib import Path\nfrom tests.test_rows_first import FORMAT, PACK, RowsFirst, SqlDumpCodec, node\n"
            "home = Path(sys.argv[1])\ncodec = SqlDumpCodec(FORMAT, first=RowsFirst(lambda: home / 'rows', PACK))\n"
            "for rows in ([], [node('fn.new::first')], [node('fn.new::a')]):\n"
            "    with codec.change(str(home / 'kb' / 'dumps')) as unit:\n        unit.put('node', rows)\n        unit.keep()\n"
            "    print('pydantic' in sys.modules)")
        done = subprocess.run([sys.executable, "-B", "-c", code, str(self.home)], cwd=ROOT, capture_output=True, text=True, check=False, timeout=60)
        self.assertEqual((done.returncode, done.stdout.split()), (0, ["False", "False", "True"]), done.stderr)

    def test_a_reference_to_nothing_is_told_before_the_files_are_written(self) -> None:
        state = self.codec.load(str(self.files))
        rows = state.rows.copy()
        rows.upsert("edge", {**rows.table("edge")[0], "dst": "fn.none"})
        write = mock.Mock()
        for folder in (self.home / "rows", None):
            with self.assertRaisesRegex(RowsRefused, "fn.none"):
                RowsFirst(lambda: folder, PACK)(state.rows, rows, state.uids, None, "x", write)
        write.assert_not_called()

    def test_a_fault_of_before_stops_no_repair_but_a_new_one_is_told_alone(self) -> None:
        self.add({**node("fn.old::a"), "type": "oldfault"}, codec=SqlDumpCodec(FORMAT))
        self.add(node("fn.new::a"))
        with self.assertRaises(RowsRefused) as told_:
            self.add({**node("fn.new::b"), "type": "newfault"})
        self.assertEqual(len(told_.exception.faults), 1)
        self.assertIn("newfault", told_.exception.faults[0])
        rows = self.codec.load(str(self.files)).rows
        rows.set_table("node", [n for n in rows.table("node") if n["type"] != "oldfault"])
        self.codec.write(str(self.files), rows)
        self.same()

    def test_files_that_cannot_be_written_leave_the_database_as_it_was(self) -> None:
        files, rows = self.bytes(), told(self.database.path)
        with mock.patch("kagkit.adapters.codec.sqldump._replace", side_effect=OSError("disk full")), self.assertRaisesRegex(OSError, "disk full"):
            self.add(node("fn.new::a"))
        self.assertEqual((self.bytes(), told(self.database.path)), (files, rows))
        self.same()

    def test_a_database_that_cannot_keep_the_rows_does_not_stop_a_write_that_is_done(self) -> None:
        with mock.patch.object(Writing, "commit", side_effect=sqlite3.OperationalError("disk full")):
            self.add(node("fn.new::a"))
        self.assertIn(b"fn.new::a", self.bytes()["node.sql"])
        self.assertEqual(self.bring_up(), "changed")  # it was taken back there, and the next command brings it up
        self.same()

    def ended(self, moment: str) -> None:
        """A process that writes `fn.new::ended` and is ended at this moment of the write."""
        self.assertEqual(subprocess.run([sys.executable, "-B", __file__, str(self.home), moment], check=False, timeout=120).returncode, 9)

    def test_ended_before_the_rename_leaves_the_state_before_in_both(self) -> None:
        files, rows = self.bytes(), told(self.database.path)
        self.ended(BEFORE_THE_RENAME)
        self.codec.load(str(self.files))  # the next command takes away what was only staged
        self.assertEqual((self.bytes(), told(self.database.path)), (files, rows))
        self.same()
        self.add(node("fn.new::a"))
        self.same()

    def test_ended_after_the_rename_the_files_are_new_and_the_database_follows(self) -> None:
        rows = told(self.database.path)
        self.ended(AFTER_THE_RENAME)
        self.assertNotIn(b"fn.new::ended", self.bytes()["node.sql"], "not yet moved into place")
        self.assertEqual(told(self.database.path), rows)
        with mock.patch.object(journal, "refuse_unknown_journal"):  # the user accepts the write that waits
            self.codec.load(str(self.files))  # the next command finishes the exchange
        self.assertIn(b"fn.new::ended", self.bytes()["node.sql"])
        self.assertEqual(self.bring_up(), "changed")
        self.same()

    def test_a_damaged_database_stops_no_write(self) -> None:
        with self.database.reading() as conn:
            page, root = conn.execute("PRAGMA page_size").fetchone()[0], conn.execute("SELECT rootpage FROM sqlite_schema WHERE name = 'node'").fetchone()[0]
        data = self.database.path.read_bytes()
        self.database.path.write_bytes(data[:(root - 1) * page] + b"\xa5" * page + data[root * page:])
        self.add(node("fn.new::a"))
        self.same()

    def test_the_program_writes_both_or_neither(self) -> None:
        kb, cache = self.home / "wiki", self.home / "cache"
        shutil.copytree(ROOT / "examples" / "shop", kb, ignore=shutil.ignore_patterns("kb.db*"))
        dumps = kb / "kb" / "dumps"
        row = {**node("rule.new"), "type": "policy_rule", "attrs_json": json.dumps({"doc_id": "shipping.md", "section": "출고 기준"}), "origin": "agent"}
        said = ("node", "--kb", str(kb / "kb"), "--evidence", "shop-docs:shipping.md:출고 기준", "--json")
        with mock.patch.dict(os.environ, {"KAG_CACHE_DIR": str(cache)}):
            before = {p.name: p.read_bytes() for p in dumps.glob("*.sql")}
            code, answered = run(record, *said, json.dumps({**row, "type": "nosuch"}))
            self.assertNotEqual(code, 0, answered)
            self.assertIn("nosuch", answered)
            self.assertEqual({p.name: p.read_bytes() for p in dumps.glob("*.sql")}, before)
            code, answered = run(record, *said, json.dumps(row))
            self.assertEqual(code, 0, answered)
            folder = FolderViewCache(cache / "views", kb / "kb", kb / "kb").rows_folder()
        state = SqlDumpCodec().load(str(dumps))
        wanted = compute_fingerprint(PACK.raw_fingerprint, state.fingerprint)
        self.assertEqual(LivingDatabase(folder, PACK).bring_up(wanted, lambda: self.fail("the database is behind the files")), "same")

    def test_ended_between_the_files_and_the_database(self) -> None:
        self.ended(BEFORE_THE_COMMIT)
        self.assertIn(b"fn.new::ended", self.bytes()["node.sql"])
        self.assertEqual(self.bring_up(), "changed")
        self.same()

    def test_where_nothing_may_be_kept_the_rows_are_checked_all_the_same(self) -> None:
        codec = SqlDumpCodec(FORMAT, first=RowsFirst(lambda: None, PACK))
        files = self.bytes()
        with self.assertRaisesRegex(RowsRefused, "'nosuch' is no type"):
            self.add({**node("fn.new::b"), "type": "nosuch"}, codec=codec)
        self.assertEqual(self.bytes(), files)
        self.add(node("fn.new::a"), codec=codec)
        self.assertNotEqual(self.bytes(), files)

    def test_rows_that_follow_from_others_are_stored_with_them(self) -> None:
        asked = []

        def attach(stored, rows, changed):
            asked.append(changed)
            rows = rows.copy()
            for table, key in changed:
                if table == "node":
                    rows.upsert("node_concept", {"node_id": key[0], "concept": rows.table("concept")[0]["key"], "evidence": "", "confidence": "heuristic"})
            return rows

        self.add(node("fn.new::a"), codec=SqlDumpCodec(FORMAT, first=RowsFirst(lambda: self.home / "rows", PACK), attach=attach))
        self.assertEqual(asked, [{("node", ("fn.new::a",))}])
        self.assertIn(b"fn.new::a", self.bytes()["node_concept.sql"])
        self.same()


if __name__ == "__main__":
    if len(sys.argv) > 2 and Path(sys.argv[1]).is_dir():
        home, moment = Path(sys.argv[1]), sys.argv[2]
        rename, connect = os.replace, LivingDatabase._connect

        def replace(source, target) -> None:  # the rename of the mark is the one that counts
            if Path(source).name != "COMMIT.tmp":
                return rename(source, target)
            if moment == BEFORE_THE_RENAME:
                os._exit(9)
            rename(source, target)
            if moment == AFTER_THE_RENAME:
                os._exit(9)

        def small(self, checks=True):  # pages that are not committed stand in the side file already
            conn = connect(self, checks)
            conn.execute("PRAGMA cache_size = 1")
            return conn

        with mock.patch.object(os, "replace", replace), mock.patch.object(LivingDatabase, "_connect", small), mock.patch.object(Writing, "commit", lambda self: os._exit(9)):
            own = SqlDumpCodec(FORMAT, first=RowsFirst(lambda: home / "rows", PACK))
            all_rows = own.load(str(home / "kb" / "dumps")).rows
            all_rows.upsert("node", node("fn.new::ended"))
            own.write(str(home / "kb" / "dumps"), all_rows)
    unittest.main()
