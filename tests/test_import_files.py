"""A changed SQL file is taken in by itself, and whatever is unusual is left to the way that reads all files."""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import ExitStack, suppress
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.state_lock import state_lock  # noqa: E402
from kagkit.adapters.store import dump_lines, import_files, living, stamps  # noqa: E402
from kagkit.adapters.store.file_tables import FILE_TABLES, GONE, TIME_LINE  # noqa: E402
from kagkit.adapters.store.import_files import Aside, Everything, FileImport, ShortWay, lines_in_database  # noqa: E402
from kagkit.adapters.store.living import SAME, LivingDatabase, rows_in  # noqa: E402
from kagkit.adapters.store.models import MODELS  # noqa: E402
from kagkit.adapters.store.rows import Writing, add, make_tables  # noqa: E402
from kagkit.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402
from kagkit.domain.record_date import all_times  # noqa: E402
from kagkit.domain.stale_note import note_lines, subject_of  # noqa: E402
from kagkit.domain.stored_tables import numbers_for  # noqa: E402
from tests.test_file_tables import linked  # noqa: E402
from tests.test_living_database import PACK  # noqa: E402
from tests.test_sync_of_rows import Changes, told  # noqa: E402

THEN = 1_700_000_000_000_000_000  # long before a test runs, so a stamp of such a file is trusted
ORDERS = "cla.shop-code/orders.py::Order"


class NotAsked(Exception):
    """The whole way began."""


class ImportFilesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb, self.files = self.home / "kb", self.home / "kb" / "dumps"
        shutil.copytree(ROOT / "examples" / "shop" / "kb", self.kb)
        self.codec, self.ticks = SqlDumpCodec(), 0
        rows = self.codec.load(str(self.files)).rows
        linked(rows, "fn.shop-code/coupons.py::apply_coupon", "rule.one", "a rule elsewhere")
        self.codec.write(str(self.files), rows)
        self.codec.write(str(self.files), rows)
        subjects = sorted({subject_of(e) for e in rows.table("evidence")})[:2]
        notes = note_lines(dict.fromkeys(subjects, "2026-01-31T09:30:00Z"))
        self.write("note", dump_lines.lines_of("note", [{**note, "uid": f"01FXV1JC12Z{n}{n}"} for n, note in enumerate(notes, 2)]))
        self.old()
        self.database = LivingDatabase(self.home / "cache", PACK)
        self.asked = 0
        self.way = self.importer(self.database)

    def importer(self, database: LivingDatabase) -> FileImport:
        return FileImport(database, self.files, lambda: state_lock(self.kb, shared=True), lambda db, files: self.whole(database, db, files))

    def whole(self, database: LivingDatabase, db: Writing, files: Everything) -> bool:
        """The whole way as far as these tests need it: today's reader settles the files, and their lines are kept beside."""
        self.asked += 1
        conn = db.connection()
        living._empty(conn)
        state = self.codec.load(str(self.files))
        SqliteStore(str(database.path)).fill(
            db, state.rows, PACK, "", uids=numbers_for(state.rows, state.uids), dates=all_times(state.rows, state.times))
        make_tables(db, FILE_TABLES)
        for table, model in (("note", MODELS["note"]), ("row_time", TIME_LINE), ("deleted_row", GONE)):
            taken = list(dump_lines.take(table, enumerate(dump_lines.lines_in(table, files.contents.get(table, b"")), 1)))
            names = [name for name in model._meta.sorted_field_names if name != "uid"]
            add(db, model, [(*((t.uid,) if table != "row_time" else ()), *(t.row[c] for c in names)) for t in taken])
        return all(dump_lines.lines_in(table, data) == lines_in_database(conn, table)
                   for table, data in files.contents.items() if table in import_files.ORDER)

    def old(self) -> None:
        """Every file that was written since is a second younger than all before."""
        for path in (*self.files.glob("*.sql"), *self.kb.glob("id-migration-*.json")):
            if path.stat().st_mtime_ns > THEN + 10**15:
                self.ticks += 1
                os.utime(path, ns=(THEN, THEN + self.ticks * 10**9))

    def lines(self, table: str) -> list[str]:
        return dump_lines.lines_in(table, (self.files / f"{table}.sql").read_bytes())

    def write(self, table: str, lines: list[str]) -> None:
        (self.files / f"{table}.sql").write_bytes(dump_lines.file_of(lines))
        self.old()

    def replace(self, table: str, old: str, new: str) -> None:
        lines = self.lines(table)
        self.assertTrue(any(old in line for line in lines), old)
        self.write(table, [line.replace(old, new) for line in lines])

    def anew(self) -> dict[str, list]:
        """What a database says that is filled from the files as they are now."""
        with tempfile.TemporaryDirectory(dir=self.home) as folder:
            other = LivingDatabase(Path(folder), PACK)
            self.assertEqual(self.importer(other).bring_up(), "whole")
            self.asked -= 1
            return self.held(other)

    def held(self, database: LivingDatabase | None = None) -> dict[str, list]:
        database = database or self.database
        found = told(database.path)
        with database.reading() as conn:
            for name in ("note", "time_line", "gone"):
                found[name] = sorted(conn.execute(f"SELECT * FROM {name}"), key=repr)
            found["said"] = conn.execute("SELECT key, value FROM build_info WHERE key NOT IN ('not_clean') ORDER BY key").fetchall()
            found["blobs"] = conn.execute("SELECT name, blob FROM dump_file ORDER BY name").fetchall()
        return found

    def test_one_changed_file(self) -> None:
        self.assertEqual(self.way.bring_up(), "whole")
        node, evidence = self.lines("node"), self.lines("evidence")
        steps = {
            "a text": lambda: self.replace("node", "'class Order in orders.py'", "'the order, it''s new'"),
            "a new number of a line": lambda: self.replace("term", "'heuristic'", "'confirmed'"),
            "a note": lambda: self.write("note", self.lines("note")[1:]),
            "a time": lambda: self.replace("row_time", self.lines("row_time")[0].split("', '")[1], "2025-03-04T05:06:07Z"),
            "less evidence": lambda: self.write("evidence", evidence[:-1]),
            "the evidence again": lambda: self.write("evidence", evidence),
            "the text again": lambda: self.write("node", node),
        }
        for name, step in steps.items():
            with self.subTest(name):
                step()
                self.assertEqual(self.way.bring_up(), "changed")
                self.assertEqual(self.asked, 1, "only the first time")
                self.assertEqual(self.held(), self.anew())
                self.assertEqual(self.way.bring_up(), "same")

    def test_a_new_link_and_a_new_row(self) -> None:
        self.way.bring_up()
        rows = self.codec.load(str(self.files)).rows
        linked(rows, "fn.shop-code/coupons.py::apply_coupon", "rule.two", "another rule elsewhere")
        self.codec.write(str(self.files), rows)
        self.old()
        self.assertEqual((self.way.bring_up(), self.asked), ("changed", 1))
        with self.database.reading() as conn:
            self.assertEqual(rows_in(conn)[0].table("node"), self.codec.load(str(self.files)).rows.table("node"))
        self.assertEqual(self.held(), self.anew())

    def any_changes(self, seeds: range) -> None:
        self.way.bring_up()
        done = set()
        for seed in seeds:
            rows: Rows = self.codec.load(str(self.files)).rows
            Changes(rows, seed).step()
            self.codec.write(str(self.files), rows)
            self.old()
            done.add(self.way.bring_up())
            self.assertEqual(self.held(), self.anew(), f"seed {seed}")
        self.assertIn("changed", done)

    def test_any_changes(self) -> None:
        self.any_changes(range(3))

    def test_any_changes_of_other_kinds(self) -> None:
        self.any_changes(range(3, 6))

    def test_any_changes_of_more_kinds(self) -> None:
        self.any_changes(range(6, 9))

    def test_nothing_changed_opens_no_file(self) -> None:
        self.way.bring_up()
        with mock.patch.object(import_files, "look", side_effect=AssertionError("a file was opened")):
            self.assertEqual(self.way.bring_up(), "same")

    def test_another_time_of_the_same_content_is_kept(self) -> None:
        self.way.bring_up()
        before = self.held()
        os.utime(self.files / "node.sql", ns=(THEN, THEN + 10**14))
        self.assertFalse(self.database.agrees_with(self.files))
        self.assertEqual((self.way.bring_up(), self.asked), ("same", 1))
        self.assertTrue(self.database.agrees_with(self.files))
        self.assertEqual(self.held(), before)

    def aside(self) -> str:
        """Why the short way does not take the files as they are; nothing of its work stays."""
        before = self.held()
        why = ""
        with suppress(NotAsked), ExitStack() as unit:
            db = self.database.begin(unit)
            conn = db.connection()
            found = stamps.look(self.files, stamps.kept(conn), lambda: THEN + 10**16, stamps.migrations(self.files))
            try:
                ShortWay(db, self.database).go(found)
            except (Aside, *import_files._REFUSED) as exc:
                why = f"{type(exc).__name__}: {exc}"
            raise NotAsked  # takes everything back
        self.assertEqual(self.held(), before)
        return why

    def test_each_reason_to_step_aside(self) -> None:
        self.way.bring_up()
        was = {path: path.read_bytes() for path in self.files.glob("*.sql")}
        node, term = self.lines("node"), self.lines("term")
        number = node[0].rsplit("'", 2)[1]
        of_term = term[0].rsplit("'", 2)[1]

        def with_number(line: str, given: str) -> str:
            head, _, end = line.rsplit("'", 2)
            return f"{head}'{given}'{end}"

        more = node[0].replace(node[0].split("VALUES ('")[1].split("'")[0], "cla.zz")
        cases = {
            "a file is gone": lambda: (self.files / "term.sql").unlink(),
            "what other files mean: deleted_row": lambda: self.write("deleted_row", ["any line"]),
            "what other files mean: id-migration": lambda: (self.kb / "id-migration-1.json").write_text("{}"),
            "another order": lambda: self.write("node", [node[1], node[0], *node[2:]]),
            "UNIQUE constraint failed": lambda: self.write("node", [node[0], node[0].replace("'Order'", "'Ordered'").replace(number, "01FXV1JC12ZZ9"), *node[1:]]),
            "a number twice": lambda: self.write("node", [*node, with_number(more, "01FXV1JC12ZZ9"), with_number(more.replace("cla.zz", "cla.zzz"), "01FXV1JC12ZZ9")]),
            "a number that another row has": lambda: self.write("node", [*node, with_number(more, of_term)]),
            "number that another row has": lambda: self.write("node", [*node, more]),
            "a reference to nothing": lambda: self.write("node", node[1:]),
            "node.sql:2": lambda: self.write("node", [node[0], node[1][:-1], *node[2:]]),
            "JSONDecodeError": lambda: self.write("node", [node[0].replace("""'{"language":""", """'{language:"""), *node[1:]]),
            "reference to nothing": lambda: self.write("node", [node[0].replace("'heuristic'", "'sure'"), *node[1:]]),
        }
        for why, change in cases.items():
            with self.subTest(why):
                change()
                self.assertIn(why, self.aside())
                (self.kb / "id-migration-1.json").unlink(missing_ok=True)
                (self.files / "deleted_row.sql").unlink(missing_ok=True)
                for path, data in was.items():
                    path.write_bytes(data)
        self.old()
        self.assertEqual((self.way.bring_up(), self.asked), ("same", 1))

    def test_the_key_of_a_deleted_row_and_lines_that_were_not_those_of_sqlite(self) -> None:
        state, node, evidence = self.codec.load(str(self.files)), self.lines("node"), self.lines("evidence")
        left, deletions = state.deletions.delete(state.rows, [f"node:{ORDERS}"], "2026-01-31T09:30:00Z", "not used")
        self.codec.write(str(self.files), left, deletions=deletions)
        self.old()
        self.way.bring_up()
        with self.database.reading() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM gone WHERE row_key = ?", (f"node:{ORDERS}",)).fetchone(), (1,))
        after = self.lines("node")
        for table, lines in (("evidence", evidence), ("node", node)):
            self.write(table, lines)
            self.assertIn("the key of a deleted one", self.aside())
            self.write("evidence", [line for line in evidence if f"'node:{ORDERS}'" not in line])
        self.write("node", after)
        with ExitStack() as unit:
            db = self.database.begin(unit)
            db.connection().execute("DELETE FROM build_info WHERE key = ?", (SAME,))
            living.put_sum(db.connection())
        self.assertIn("were not those of SQLite", self.aside())

    def test_when_the_whole_way_refuses_the_state_before_stays(self) -> None:
        self.way.bring_up()
        before = self.held()
        self.write("node", self.lines("node")[1:])
        way = FileImport(self.database, self.files, lambda: state_lock(self.kb, shared=True), mock.Mock(side_effect=NotAsked))
        with self.assertRaises(NotAsked):
            way.bring_up()
        self.assertEqual(self.held(), before)

    def test_a_writer_between_the_look_and_the_commit(self) -> None:
        self.way.bring_up()
        before, real = self.held(), ShortWay.go
        self.replace("node", "class Order in", "one class Order in")

        def writing(*words: str):
            left = list(words)

            def go(short: ShortWay, found: stamps.Found) -> None:
                real(short, found)
                if left:
                    self.replace("node", "class Order in", f"{left.pop()} class Order in")

            return mock.patch.object(ShortWay, "go", go)

        with writing("two", "three"), self.assertRaisesRegex(ValueError, "are being changed while they are read"):
            self.way.bring_up()
        self.assertEqual(self.held(), before)
        with writing("four"):
            self.assertEqual(self.way.bring_up(), "changed")
        self.assertIn("four class Order in", str(self.held()["node"]))
        self.assertEqual((self.held(), self.asked), (self.anew(), 1))

    def test_a_damaged_database_is_filled_anew(self) -> None:
        self.way.bring_up()
        place = sqlite3.connect(self.database.path, isolation_level=None)
        place.execute("UPDATE build_info SET value = 'x' WHERE key = 'content_hash'")  # without the sum of the pages
        place.close()
        self.replace("node", "'class Order in orders.py'", "'another text'")
        self.assertEqual((self.way.bring_up(), self.asked), ("whole", 2))
        self.assertEqual(self.held(), self.anew())

    def test_the_stamps_are_those_of_the_files(self) -> None:
        self.way.bring_up()
        with self.database.reading() as conn:
            self.assertEqual({name for name in stamps.kept(conn)}, {path.stem for path in self.files.glob("*.sql")})
            self.assertTrue(all(stamp.trusted for stamp in stamps.kept(conn).values()))


if __name__ == "__main__":
    unittest.main()
