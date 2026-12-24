"""Rows that break a rule stand beside the tables: every one is read, named and written back, whoever changes what else."""

from __future__ import annotations

import random
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.store import living_codec  # noqa: E402
from kagkit.adapters.store.first import RowsFirst  # noqa: E402
from kagkit.adapters.store.refused import Refused, refused_in  # noqa: E402
from kagkit.adapters.store.sqlite_store import faults_of  # noqa: E402
from kagkit.application.removal_uc import delete_rows  # noqa: E402
from kagkit.domain.faults import RowsRefused  # noqa: E402
from kagkit.domain.model import TABLE_ORDER, row_pk_tuple  # noqa: E402
from kagkit.domain.record_date import all_times  # noqa: E402
from kagkit.domain.row_uids import key_of  # noqa: E402
from tests.living_codec import LivingCodec  # noqa: E402
from tests.rows_contract import A, B, CLOCK, PACK, SEED, node  # noqa: E402
from tests.test_file_tables import linked  # noqa: E402

FILES = SqlDumpCodec("sqldump-4", clock=CLOCK)
# Table -> a text of one of its lines, and what a merge or a hand makes of it: a rule of the row, of its type, or a name that is not there.
BROKEN = {
    "node": ("'function'", "'no-such-type'"), "edge": ("'calls'", "'no-such-relation'"), "evidence": ("'code'", "'no-such-kind'"),
    "chunk": ("'app'", "'no-such-source'"), "chunk_node": ("'heuristic'", "'sure'"), "concept": ("'heuristic'", "'sure'"),
    "review": ("'pass'", "'perhaps'"),
}


class RefusedRowsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.files = self.home / "kb" / "dumps"
        self.files.mkdir(parents=True)
        self.dir, self.codec = str(self.files), LivingCodec(self.home / "cache")
        with self.codec.change(self.dir) as unit:
            for table, rows in SEED.items():
                unit.put(table, rows)
            self.assertEqual(unit.keep(), ())

    def lines(self, table: str) -> list[str]:
        return (self.files / f"{table}.sql").read_text(encoding="utf-8").splitlines(True)

    def put(self, table: str, lines: list[str]) -> None:
        (self.files / f"{table}.sql").write_text("".join(lines), encoding="utf-8")

    def spoil(self, table: str, was: str, now: str) -> str:
        """The first line that holds `was` says `now` instead. Returns it."""
        lines = self.lines(table)
        at = next(n for n, line in enumerate(lines) if was in line)
        lines[at] = lines[at].replace(was, now, 1)
        self.put(table, lines)
        return lines[at]

    def refused(self) -> list[Refused]:
        way = self.codec.way(self.dir)
        way.bring_up()
        with way.database.reading() as conn:
            return refused_in(conn)

    def as_the_files_say(self) -> None:
        """All rows, numbers, times, notes and faults are those that the reader of the files finds."""
        with self.codec.look(self.dir) as unit, FILES.look(self.dir) as files:
            rows, wanted = unit.everything(), files.everything()
            self.assertEqual(rows.to_dict(), wanted.to_dict())
            self.assertEqual((unit.uids(), unit.times(), unit.notes(), unit.mark()), (files.uids(), files.times(), files.notes(), files.mark()))
            self.assertEqual(faults_of(rows, PACK), faults_of(wanted, PACK))
            dates = all_times(wanted, files.times())
            for table in TABLE_ORDER:
                self.assertEqual(unit.find(table), files.find(table), table)
        self.assertEqual(self.codec.state(self.dir).dates, dates)

    def test_a_row_of_every_table_is_read_and_named(self) -> None:
        for table, (was, now) in BROKEN.items():
            whole = self.lines(table)
            with self.subTest(table):
                self.spoil(table, was, now)
                refused = self.refused()
                self.assertIn(table, {r.table for r in refused})
                self.assertTrue(all(r.reason and "constraint" not in r.reason for r in refused), refused)
                self.as_the_files_say()
                with self.codec.look(self.dir) as unit, FILES.look(self.dir) as files:
                    told, faults = unit.refused(), faults_of(files.everything(), PACK)
                self.assertTrue(faults)
                self.assertEqual([said for said in faults if not any(said in reason for _, _, reason in told)], [])
                self.assertEqual({(file, key) for file, key, _ in told}, {(f"{r.table}.sql", "|".join(map(str, row_pk_tuple(r.table, r.row)))) for r in refused})
            self.put(table, whole)
        self.assertEqual(self.refused(), [])

    def test_what_refers_to_a_refused_row_says_so(self) -> None:
        bad = self.spoil("node", "'function'", "'no-such-type'").split("'")[1]
        said = {key_of(r.table, r.row): r.reason for r in self.refused()}
        self.assertIn("no-such-type", said.pop(("node", (bad,))))
        others = [reason for reason in said.values() if f"{bad!r} breaks a rule itself" in reason]
        self.assertTrue(others, said)

    def test_a_relation_to_nothing_is_taken_when_its_end_comes(self) -> None:
        lost = next(line for line in self.lines("node") if f"('{B}'" in line)
        self.put("node", [line for line in self.lines("node") if line != lost])
        before = {table: self.lines(table) for table in ("edge", "evidence", "review")}
        self.assertIn(("edge", (A, "calls", B)), {key_of(r.table, r.row) for r in self.refused()})
        with self.codec.change(self.dir) as unit:
            unit.put("node", [next(row for row in SEED["node"] if row["id"] == B)])
            self.assertEqual(unit.keep(), ())
        self.assertEqual(self.refused(), [])
        self.assertEqual({table: self.lines(table) for table in before}, before)

    def broken_at_random(self, seed: int) -> None:
        r, kept = random.Random(seed), {}
        for table in r.sample(sorted(BROKEN), 3):
            kept[table] = self.spoil(table, *BROKEN[table])
        for n in range(2):
            with self.codec.change(self.dir) as unit:
                unit.put("node", [node(f"fn.app/n{n}.py::run", summary=str(r.random()))])
                self.assertEqual(unit.keep(), ())
            for table, line in kept.items():
                self.assertIn(line, self.lines(table), (seed, n, table))
        self.as_the_files_say()

    def test_no_broken_line_is_lost_1(self) -> None:
        self.broken_at_random(1)

    def test_no_broken_line_is_lost_2(self) -> None:
        self.broken_at_random(2)

    def test_no_broken_line_is_lost_3(self) -> None:
        self.broken_at_random(3)

    def test_no_broken_line_is_lost_4(self) -> None:
        self.broken_at_random(4)

    def test_a_refused_row_is_found_corrected_and_deleted_by_its_key(self) -> None:
        self.spoil("concept", "'heuristic'", "'sure'")
        bad = next(r.row for r in self.refused() if r.table == "concept")
        with self.codec.change(self.dir) as unit:
            self.assertEqual(unit.get("concept", (bad["key"],)), bad)
            unit.put("concept", [{**bad, "confidence": "heuristic"}])
            self.assertEqual(unit.keep(), ())
        self.assertEqual(self.refused(), [])
        gone = self.spoil("node", "'function'", "'no-such-type'").split("'")[1]
        done = delete_rows(self.codec, self.dir, PACK, CLOCK, [f"node:{gone}"], reason="wrong", apply=True)
        self.assertTrue(done.ok, done.error)
        self.assertEqual(self.refused(), [])
        with self.codec.look(self.dir) as unit:
            self.assertEqual((unit.get("node", (gone,)), unit.deletions().keys() >= {f"node:{gone}"}), (None, True))

    def test_a_new_fault_is_refused_beside_an_old_one(self) -> None:
        self.spoil("concept", "'heuristic'", "'sure'")
        before = {table: self.lines(table) for table in SEED}
        with self.codec.change(self.dir) as unit:
            unit.put("edge", [{**SEED["edge"][0], "dst": "fn.none"}])
            with self.assertRaisesRegex(RowsRefused, "fn.none") as told:
                unit.keep()
        self.assertEqual(len(told.exception.every), 1)
        self.assertEqual({table: self.lines(table) for table in SEED}, before)

    def test_a_pull_during_a_change_of_a_broken_wiki_is_not_undone(self) -> None:
        self.spoil("concept", "'heuristic'", "'sure'")
        with self.codec.change(self.dir) as unit:
            unit.put("node", [node("fn.app/mine.py::run")])
            pulled = self.lines("node")[0].replace("fn.app/", "fn.app/0")
            self.put("node", [pulled, *self.lines("node")])
            with self.assertRaisesRegex(ValueError, "run this again"):
                unit.keep()
        self.assertIn(pulled, self.lines("node"))

    def test_no_copy_is_smaller_than_the_wiki(self) -> None:
        self.spoil("concept", "'heuristic'", "'sure'")
        self.assertTrue(self.refused())
        place = self.home / "copy.db"
        self.assertFalse(self.codec.way(self.dir).database.copy_to(place))
        self.assertFalse(place.exists())

    def test_a_sound_state_from_another_way_leaves_no_refused_row(self) -> None:
        whole = self.lines("concept")
        self.spoil("concept", "'heuristic'", "'sure'")
        self.assertTrue(self.refused())
        self.put("concept", whole)
        state, database = FILES.load(self.dir), self.codec.way(self.dir).database
        with database.take(state.rows, "x", state.uids, None)[0]:
            pass
        with database.reading() as conn:
            self.assertEqual(refused_in(conn), [])

    def test_a_link_to_another_wiki_is_no_refused_row(self) -> None:
        rows = FILES.read(self.dir)
        linked(rows, A, "rule.one", "a rule elsewhere")
        self.codec.write(self.dir, rows)
        self.assertEqual(self.refused(), [])
        self.as_the_files_say()

    def test_in_memory_it_is_the_same(self) -> None:
        self.spoil("node", "'function'", "'no-such-type'")
        first = RowsFirst(lambda: None, PACK)
        codec = living_codec.LivingCodec(SqlDumpCodec("sqldump-4", clock=CLOCK, first=first), first, CLOCK)
        with codec.look(self.dir) as unit, FILES.look(self.dir) as files:
            self.assertEqual(unit.everything().to_dict(), files.everything().to_dict())


if __name__ == "__main__":
    unittest.main()
