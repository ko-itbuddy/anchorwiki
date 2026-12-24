"""The port `rows` read from the living database: the contract, and what only a database can show. All names are invented."""

from __future__ import annotations

import json
import os
import sys
import threading
import unittest
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.store import look as looks, opened, unit as units  # noqa: E402
from kagkit.adapters.store.sqlite_store import faults_of  # noqa: E402
from kagkit.application.removal_uc import delete_rows, restore_rows  # noqa: E402
from kagkit.domain.model import TABLE_ORDER, TABLE_SPECS, row_pk_tuple  # noqa: E402
from kagkit.domain.stored_tables import with_parents  # noqa: E402
from kagkit.ports.rows import FINDABLE  # noqa: E402
from tests.living_codec import LivingCodec  # noqa: E402
from tests.rows_contract import A, AB, B, CLOCK, D, PACK, SEED, RowsContract, node  # noqa: E402
from tests.test_file_tables import linked  # noqa: E402
from tests.test_rows_contract import TestRowsFromFiles  # noqa: E402

THEN = 1_700_000_000_000_000_000  # long before a test runs, so a stamp of such a file is trusted


class TestRowsFromTheDatabase(RowsContract, unittest.TestCase):
    today = TestRowsFromFiles.codec
    new_kb = TestRowsFromFiles.new_kb
    stored = TestRowsFromFiles.stored
    test_a_fault_of_the_form_is_told = TestRowsFromFiles.test_a_fault_of_the_form_is_told

    def codec(self) -> Any:
        return LivingCodec()

    def other_process(self) -> str:
        return "from tests.living_codec import LivingCodec\ncodec = LivingCodec()"

    def units(self) -> Iterator[tuple[str, Any]]:
        yield "database", self.codec()

    def test_no_search_reads_a_whole_table(self) -> None:
        self.seed()
        plans: list[str] = []

        def ask(conn: Any, query: Any) -> Any:
            sql, given = opened._SPELLING.get_sql_context().sql(query).query()
            plans.extend(f"{r[3]} in {sql}" for r in conn.execute(f"EXPLAIN QUERY PLAN {sql}", given) if r[3].startswith("SCAN") and "json_each" not in r[3])
            return opened.ask(conn, query)

        with mock.patch.object(looks, "ask", ask), self.look() as unit:
            for table in TABLE_ORDER:
                row = SEED[table][-1]
                self.assertEqual(unit.get(table, row_pk_tuple(table, row)), row)
                for column in FINDABLE[table]:
                    self.assertIn(row, unit.find(table, **{column: row[column]}))
                    unit.find(table, **{column: [row[column], "none"]})
            unit.find("chunk", parent_id=None)
            unit.find("chunk", parent_id=[None, "c1"])
            unit.about([(table, row_pk_tuple(table, row)) for table in TABLE_ORDER for row in SEED[table]])
            unit.times([f"node:{A}"])
        self.assertEqual(plans, [])

    def test_a_question_opens_no_file(self) -> None:
        self.seed()
        for path in Path(self.dir).glob("*.sql"):
            os.utime(path, ns=(THEN, THEN))
        with self.look():  # it sees that the times alone are others
            pass
        real = Path.read_bytes

        def read(path: Path) -> bytes:
            self.assertNotEqual(path.suffix, ".sql")
            return real(path)

        with mock.patch.object(Path, "read_bytes", read), self.look() as unit:
            self.assertEqual(unit.everything().counts(), {table: len(rows) for table, rows in SEED.items()})
            self.assertEqual((unit.deletions().keys(), unit.format_errors()), (frozenset(), []))

    def test_what_a_row_needs_is_what_the_rows_in_memory_say(self) -> None:
        self.seed()
        every = [(table, row_pk_tuple(table, row)) for table in TABLE_ORDER for row in SEED[table]]
        with self.look() as unit:
            rows = unit.everything()
            for keys in (*([key] for key in every), every, [], [("chunk", ("none",)), ("evidence", ("node:a|b", 1)), ("review", ("no key", 1))]):
                with self.subTest(keys=keys[:1]):
                    found, wanted = unit.about(keys), with_parents(rows, keys)
                    self.assertEqual({t: found.table(t) for t in TABLE_ORDER}, {t: wanted.table(t) for t in TABLE_ORDER})

    def test_rows_of_links_to_other_wikis(self) -> None:
        self.seed()
        rows = self.today().read(self.dir)
        linked(rows, A, "rule.one", "a rule elsewhere")
        self.assertEqual(self.today().write(self.dir, rows), ())
        with self.look() as unit, self.today().look(self.dir) as files:
            for table in TABLE_ORDER:
                self.assertEqual(unit.find(table), files.find(table), table)
            there = unit.find("node", type="ext.item")
            self.assertEqual([n["label"] for n in there], ["a rule elsewhere"])
            edge = unit.find("edge", dst=there[0]["id"])[0]
            self.assertEqual((edge["src"], unit.get("node", (there[0]["id"],))), (A, there[0]))
            key = ("edge", (edge["src"], edge["rel"], edge["dst"]))
            self.assertEqual(unit.about([key]).counts(), files.about([key]).counts())
            self.assertEqual((unit.uids(), unit.times(), unit.everything().counts()), (files.uids(), files.times(), files.everything().counts()))

    def test_deletions_are_those_of_the_files(self) -> None:
        self.seed()
        folder = Path(self.dir)
        before = {name: (folder / name).read_bytes() for name in ("node.sql", "evidence.sql")}
        delete_rows(self.codec(), self.dir, PACK, CLOCK, [f"node:{D}"], reason="nothing calls it", apply=True)
        for what in ("deleted", "and brought back by a merge"):
            with self.subTest(what), self.look() as unit, self.today().look(self.dir) as files:
                self.assertEqual(unit.deletions().lines(), files.deletions().lines())
                self.assertEqual((unit.deletions().keys(), unit.get("node", (D,))), (frozenset({f"node:{D}"}), None))
                self.assertEqual((unit.format_errors(), unit.times()), (files.format_errors(), files.times()))
            for name, content in before.items():
                (folder / name).write_bytes(content)
        (folder.parent / "id-migration-1.json").write_text(json.dumps({"moved_paths": {D: B}}), encoding="utf-8")
        with self.look() as unit, self.today().look(self.dir) as files:
            self.assertEqual((unit.deletions().keys(), unit.deletions().moves), (files.deletions().keys(), files.deletions().moves))
            self.assertIsNone(unit.get("node", (B,)))

    def test_deletions_that_changed_meanwhile_are_not_mixed_in(self) -> None:
        self.seed()
        delete_rows(self.codec(), self.dir, PACK, CLOCK, [f"node:{D}"], reason="nothing calls it", apply=True)
        path = Path(self.dir) / "deleted_row.sql"
        good = path.read_bytes()

        def write() -> None:  # another table: that is no matter of the deletions
            with self.today().change(self.dir) as change:
                change.put("node", [node(A, summary="written meanwhile")])
                change.keep()

        with self.look() as unit:
            other = threading.Thread(target=write, daemon=True)
            other.start()
            other.join(30)
            self.assertEqual((unit.deletions().keys(), unit.get("node", (A,))["summary"]), ({f"node:{D}"}, ""))
            for data in (good.replace(b"nothing calls it", b"nobody calls it"), None):
                path.write_bytes(data) if data else path.unlink()
                with self.assertRaisesRegex(ValueError, "were changed while this was read"):
                    unit.deletions()
            path.write_bytes(good)
            self.assertEqual(unit.deletions().keys(), {f"node:{D}"})

    def test_a_key_of_several_parts(self) -> None:
        self.seed()
        with self.look() as unit:
            for table in TABLE_ORDER:
                for row in SEED[table]:
                    self.assertEqual(unit.get(table, tuple(row[c] for c in TABLE_SPECS[table][1])), row)
            self.assertIsNone(unit.get("edge", (AB[2], AB[1], AB[0])))

    # A change

    def over_the_files(self) -> Any:
        """Whether a change went over the files."""
        return mock.patch.object(SqlDumpCodec, "write", autospec=True, side_effect=SqlDumpCodec.write)

    def merged(self) -> None:
        """As a merge leaves it: a row is gone, and the other side brought a former name of it."""
        self.seed()
        for table in ("node", "evidence"):
            path = Path(self.dir) / f"{table}.sql"
            path.write_bytes(b"".join(line for line in path.read_bytes().splitlines(True) if D.encode() not in line))
        path = Path(self.dir) / "former_name.sql"
        path.write_bytes(path.read_bytes().replace(f", '{A}'".encode(), f", '{D}'".encode()))

    def test_an_ordinary_change_goes_through_the_database(self) -> None:
        self.seed()
        with self.over_the_files() as write:
            with self.change() as unit:
                unit.put("node", [node(A, summary="one"), node("fn.app/new.py::run")])
                unit.take("review", [(f"node:{B}", 1)])
                self.assertEqual(unit.keep(), ())
            delete_rows(self.codec(), self.dir, PACK, CLOCK, [f"node:{D}"], reason="nothing calls it", apply=True)
        self.assertEqual(write.call_count, 0)

    def test_a_wiki_that_a_merge_broke_can_be_repaired(self) -> None:
        self.merged()
        with self.look() as unit, self.today().look(self.dir) as files:
            self.assertEqual((unit.everything().to_dict(), unit.mark()), (files.everything().to_dict(), files.mark()))
        with self.change() as unit:
            self.assertEqual([row["node"] for row in unit.find("former_name")], [D])
            unit.put("node", [node(A, summary="repaired")])
            self.assertEqual(unit.keep(), ())
        with self.look() as unit, self.today().look(self.dir) as files:
            self.assertEqual((unit.find("former_name"), unit.get("node", (A,))["summary"]), ([], "repaired"))
            self.assertEqual((unit.everything().to_dict(), unit.uids(), unit.times()), (files.everything().to_dict(), files.uids(), files.times()))

    def test_a_wiki_of_a_newer_program_is_refused_as_over_the_files(self) -> None:
        self.seed()
        path = Path(self.dir) / "node.sql"
        path.write_bytes(path.read_bytes().replace(b"'function'", b"'ext.newer'", 1))
        said = []
        for codec in (self.today(), self.codec()):
            with self.assertRaisesRegex(ValueError, "needs a newer version") as told, codec.change(self.dir):
                pass
            said.append(str(told.exception))
        self.assertEqual(*said)

    def test_a_file_that_changes_during_a_change_stops_it(self) -> None:
        self.seed()
        path = Path(self.dir) / "concept.sql"
        with self.change() as unit:
            unit.put("node", [node(A, summary="lost")])
            path.write_bytes(path.read_bytes().replace(b"'spare', 'spare'", b"'spare', 'by hand'"))
            before = self.stored(self.dir)
            with self.assertRaisesRegex(ValueError, "nothing was written"):
                unit.keep()
        self.assertEqual(self.stored(self.dir), before)
        self.assertEqual((self.got("concept", ("spare",))["phrase"], self.got("node", (A,))["summary"]), ("by hand", ""))

    def test_a_foreign_file_after_our_rename_is_read_next(self) -> None:
        self.seed()
        path = Path(self.dir) / "node.sql"
        real = units.placed

        def placed(folder: Path, staged: Any) -> Any:
            beside = folder.parent / "foreign"
            beside.write_bytes(path.read_bytes().replace(b"'ours'", b"'them'"))  # as long as ours
            os.replace(beside, path)
            return real(folder, staged)

        with mock.patch.object(units, "placed", placed), self.change() as unit:
            unit.put("node", [node(A, summary="ours")])
            with self.assertRaisesRegex(ValueError, "node.sql"):
                unit.keep()
        self.assertEqual(self.got("node", (A,))["summary"], "them")

    def test_after_a_merge_that_left_another_order(self) -> None:
        """A write puts the lines in order, as the one over the files does."""
        twin = self.twin()
        for folder in (self.dir, twin):
            path = Path(folder) / "concept.sql"
            path.write_bytes(b"".join(reversed(path.read_bytes().splitlines(True))))
            times = Path(folder) / "row_time.sql"
            lines = times.read_bytes().splitlines(True)
            times.write_bytes(b"".join([*lines, lines[0]]))
        self.both(twin, lambda u: u.put("node", [node(A, summary="written")]))
        self.both(twin, lambda u: u.put("node", [node(A, summary="again")]))

    def test_a_row_that_a_merge_kept_has_its_number_after_a_restore(self) -> None:
        """One side deleted it, the other changed it, and the merge kept both lines."""
        self.seed()
        path = Path(self.dir) / "node.sql"
        line = next(x for x in path.read_bytes().splitlines(True) if f"('{D}'".encode() in x)
        with self.look() as unit:
            number = unit.uids()["node", (D,)]
        self.assertTrue(delete_rows(self.codec(), self.dir, PACK, CLOCK, [f"node:{D}"], reason="nothing calls it", apply=True).ok)
        path.write_bytes(b"".join(sorted([*path.read_bytes().splitlines(True), line.replace(b"'run', ''", b"'run', 'a better text'")])))
        with self.change() as unit:
            unit.put("node", [node(A, summary="an unrelated change")])
            self.assertEqual(unit.keep(), ())
        done = restore_rows(self.codec(), self.dir, PACK, CLOCK, [f"node:{D}"], faults_of, apply=True)
        self.assertTrue(done.ok, done.error)
        with self.look() as unit:
            self.assertEqual((unit.get("node", (D,))["summary"], unit.uids()["node", (D,)]), ("a better text", number))

    def test_moved_ids_are_written_down_inside_a_change(self) -> None:
        self.seed()
        delete_rows(self.codec(), self.dir, PACK, CLOCK, [f"node:{D}"], reason="nothing calls it", apply=True)
        new = "fn.app/moved.py::run"
        with self.change() as unit:
            unit.put("node", [node(new)])
            (Path(self.dir).parent / "id-migration-1.json").write_text(json.dumps({"moved_paths": {D: new}}), encoding="utf-8")
            unit.keep()
        with self.look() as unit, self.today().look(self.dir) as files:
            self.assertEqual((unit.find("node"), unit.deletions().keys()), (files.find("node"), files.deletions().keys()))


del RowsContract, TestRowsFromFiles  # else this file runs them once more


if __name__ == "__main__":
    unittest.main()
