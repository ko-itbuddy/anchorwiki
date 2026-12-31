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
from tests.living_codec import WikiCodec, example_rows, format_of  # noqa: E402
from gungye_wiki.adapters.state_lock import state_lock  # noqa: E402
from gungye_wiki.adapters.store import dump_lines, import_files, living, stamps  # noqa: E402
from gungye_wiki.adapters.store.import_files import Aside, FileImport, ShortWay  # noqa: E402
from gungye_wiki.adapters.store.living import SAME, LivingDatabase, rows_in  # noqa: E402
from gungye_wiki.domain import tsid  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.stale_note import note_lines, note_number, subject_of  # noqa: E402
from tests.test_file_tables import linked  # noqa: E402
from tests.test_living_database import PACK  # noqa: E402
from tests.test_sync_of_rows import Changes, told  # noqa: E402

THEN = 1_700_000_000_000_000_000  # long before a test runs, so a stamp of such a file is trusted
ORDERS = "cla.shop-code/orders.py::Order"


class TakenBack(Exception):
    """The end of a trial of the short way."""


class ImportFilesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb, self.files = self.home / "kb", self.home / "kb" / "dumps"
        shutil.copytree(ROOT / "examples" / "shop" / "kb", self.kb, ignore=tests.AS_IN_GIT)
        rows = example_rows("shop").copy()
        for old in self.files.glob("*.sql"):
            old.unlink()
        cfg = self.kb / "kb.toml"
        cfg.write_text(cfg.read_text(encoding="utf-8").replace('codec = "sqldump-6"', 'codec = "sqldump-5"'), encoding="utf-8", newline="\n")
        self.codec, self.ticks = WikiCodec(dump_format="sqldump-5"), 0
        linked(rows, "fn.shop-code/coupons.py::apply_coupon", "rule.one", "a rule elsewhere")
        self.codec.write(str(self.files), rows)
        self.codec.write(str(self.files), rows)
        subjects = sorted({subject_of(e) for e in rows.table("evidence")})[:2]
        notes = note_lines(dict.fromkeys(subjects, "2026-01-31T09:30:00Z"))
        self.write("note", dump_lines.lines_of("note", [{**note, "uid": tsid.to_text(note_number(note))} for note in notes]))
        self.old()
        self.database = LivingDatabase(self.home / "cache", PACK)
        self.way = self.importer(self.database)

    def importer(self, database: LivingDatabase) -> FileImport:
        return FileImport(database, self.files, lambda: state_lock(self.kb, shared=True), format_of(str(self.files)))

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
                self.assertEqual(self.held(), self.anew())
                self.assertEqual(self.way.bring_up(), "same")

    def test_a_new_link_and_a_new_row(self) -> None:
        self.way.bring_up()
        rows = self.codec.load(str(self.files)).rows
        linked(rows, "fn.shop-code/coupons.py::apply_coupon", "rule.two", "another rule elsewhere")
        self.codec.write(str(self.files), rows)
        self.old()
        self.assertEqual(self.way.bring_up(), "changed")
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
        self.assertEqual(self.way.bring_up(), "same")
        self.assertTrue(self.database.agrees_with(self.files))
        self.assertEqual(self.held(), before)

    def aside(self) -> str:
        """Why the short way does not take the files as they are; nothing of its work stays."""
        before = self.held()
        why = ""
        with suppress(TakenBack), ExitStack() as unit:
            db = self.database.begin(unit)
            conn = db.connection()
            found = stamps.look(self.files, stamps.kept(conn), lambda: THEN + 10**16, stamps.migrations(self.files))
            try:
                ShortWay(db, self.database, format_of(str(self.files))).go(found)
            except Aside as exc:
                why = str(exc)
            raise TakenBack  # takes everything back
        self.assertEqual(self.held(), before)
        return why

    def test_each_reason_to_step_aside(self) -> None:
        empty = self.files / "former_name.sql"
        empty.write_bytes(b"")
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
            "a file is gone": empty.unlink,  # one with rows is refused
            "what other files mean: deleted_row": lambda: self.write("deleted_row", ["any line"]),
            "what other files mean: id-migration": lambda: (self.kb / "id-migration-1.json").write_text("{}"),
            "another order": lambda: self.write("node", [node[1], node[0], *node[2:]]),
            "UNIQUE constraint failed": lambda: self.write("node", [node[0], node[0].replace("'Order'", "'Ordered'").replace(number, "01FXV1JC12ZZ9"), *node[1:]]),
            "a number twice": lambda: self.write("node", [*node, with_number(more, "01FXV1JC12ZZ9"), with_number(more.replace("cla.zz", "cla.zzz"), "01FXV1JC12ZZ9")]),
            "a number that another row has": lambda: self.write("node", [*node, with_number(more, of_term)]),
            "number that another row has": lambda: self.write("node", [*node, more]),
            "a reference to nothing": lambda: self.write("node", node[1:]),
            "node.sql:2": lambda: self.write("node", [node[0], node[1][:-1], *node[2:]]),
            "JSONDecodeError|CHECK constraint failed: attrs_json": lambda: self.write("node", [node[0].replace("""'{"language":""", """'{language:"""), *node[1:]]),
            "reference to nothing": lambda: self.write("node", [node[0].replace("'heuristic'", "'sure'"), *node[1:]]),
        }
        for why, change in cases.items():
            with self.subTest(why):
                change()
                self.assertRegex(self.aside(), why)  # for broken JSON the version of SQLite decides who is first to say it
                (self.kb / "id-migration-1.json").unlink(missing_ok=True)
                (self.files / "deleted_row.sql").unlink(missing_ok=True)
                for path, data in was.items():
                    path.write_bytes(data)
        self.old()
        self.assertEqual(self.way.bring_up(), "same")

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
        self.write("node", [*self.lines("node"), "no line of ours"])
        with self.assertRaisesRegex(ValueError, "node.sql:"):
            self.way.bring_up()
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
        self.assertEqual(self.held(), self.anew())

    def test_a_damaged_database_is_filled_anew(self) -> None:
        self.way.bring_up()
        place = sqlite3.connect(self.database.path, isolation_level=None)
        place.execute("UPDATE build_info SET value = 'x' WHERE key = 'content_hash'")  # without the sum of the pages
        place.close()
        self.replace("node", "'class Order in orders.py'", "'another text'")
        self.assertEqual(self.way.bring_up(), "whole")
        self.assertEqual(self.held(), self.anew())

    def test_the_stamps_are_those_of_the_files(self) -> None:
        self.way.bring_up()
        with self.database.reading() as conn:
            self.assertEqual({name for name in stamps.kept(conn)}, {path.stem for path in self.files.glob("*.sql")})
            self.assertTrue(all(stamp.trusted for stamp in stamps.kept(conn).values()))


if __name__ == "__main__":
    unittest.main()
