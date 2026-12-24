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
from kagkit.adapters.store import opened, unit as units  # noqa: E402
from kagkit.adapters.store.import_files import FileImport  # noqa: E402
from kagkit.adapters.store.living import LivingDatabase  # noqa: E402
from kagkit.application.removal_uc import delete_rows  # noqa: E402
from kagkit.domain.model import TABLE_ORDER, TABLE_SPECS, row_pk_tuple  # noqa: E402
from kagkit.domain.stored_tables import with_parents  # noqa: E402
from kagkit.ports.rows import FINDABLE  # noqa: E402
from tests.rows_contract import A, AB, B, CLOCK, D, PACK, SEED, RowsContract, node  # noqa: E402
from tests.test_file_tables import linked  # noqa: E402
from tests.test_rows_contract import TestRowsFromFiles  # noqa: E402

THEN = 1_700_000_000_000_000_000  # long before a test runs, so a stamp of such a file is trusted


class ReadsTheDatabase:
    """Looks at the living database and writes the files as the codec does."""

    def __init__(self, codec: SqlDumpCodec) -> None:
        self._codec = codec

    def __getattr__(self, name: str) -> Any:
        return getattr(self._codec, name)

    def look(self, dump_dir: str, *tables: str) -> Any:
        files = Path(dump_dir)
        way = FileImport(LivingDatabase(files.parents[1] / "cache", PACK), files, lambda: self._codec._reading(dump_dir))
        return units.look(way, files, CLOCK, tables)


class TestRowsFromTheDatabase(RowsContract, unittest.TestCase):
    today = TestRowsFromFiles.codec
    new_kb = TestRowsFromFiles.new_kb
    stored = TestRowsFromFiles.stored
    other_process = TestRowsFromFiles.other_process
    test_a_fault_of_the_form_is_told = TestRowsFromFiles.test_a_fault_of_the_form_is_told

    def codec(self) -> Any:
        return ReadsTheDatabase(self.today())

    def units(self) -> Iterator[tuple[str, Any]]:
        yield "database", self.codec()

    def test_no_search_reads_a_whole_table(self) -> None:
        self.seed()
        plans: list[str] = []

        def ask(conn: Any, query: Any) -> Any:
            sql, given = opened._SPELLING.get_sql_context().sql(query).query()
            plans.extend(f"{r[3]} in {sql}" for r in conn.execute(f"EXPLAIN QUERY PLAN {sql}", given) if r[3].startswith("SCAN") and "json_each" not in r[3])
            return opened.ask(conn, query)

        with mock.patch.object(units, "ask", ask), self.look() as unit:
            for table in TABLE_ORDER:
                row = SEED[table][-1]
                self.assertEqual(unit.get(table, row_pk_tuple(table, row)), row)
                for column in FINDABLE[table]:
                    self.assertIn(row, unit.find(table, **{column: row[column]}))
                    unit.find(table, **{column: [row[column], "none"]})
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

    def test_mark_follows_the_rows(self) -> None:
        """The units that change are those of the files here, and they give a state another mark."""
        self.seed()

        def mark() -> str:
            with self.look() as unit:
                return unit.mark()

        first = mark()
        self.assertEqual(mark(), first)
        with self.look("node") as unit:
            self.assertEqual(unit.mark(), first)
        with self.change() as change:
            change.put("node", [node(A, summary="other")])
            change.keep()
        self.assertNotEqual(mark(), first)

    def test_a_key_of_several_parts(self) -> None:
        self.seed()
        with self.look() as unit:
            for table in TABLE_ORDER:
                for row in SEED[table]:
                    self.assertEqual(unit.get(table, tuple(row[c] for c in TABLE_SPECS[table][1])), row)
            self.assertIsNone(unit.get("edge", (AB[2], AB[1], AB[0])))


del RowsContract, TestRowsFromFiles  # else this file runs them once more


if __name__ == "__main__":
    unittest.main()
