"""The looks of one command have one opening of the database, and each of them still sees what the files say now. All names are invented."""

from __future__ import annotations

import contextvars
import dataclasses
import sqlite3
import sys
import threading
import unittest
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from gungye_wiki.adapters.store import living, one_opening  # noqa: E402
from gungye_wiki.adapters.store.first import RowsFirst  # noqa: E402
from tests.rows_contract import PACK, node  # noqa: E402
from tests.test_living_codec import _Wiki  # noqa: E402

LATER = node("fn.app/later.py::run")


class TestOneOpening(_Wiki):
    def setUp(self) -> None:
        super().setUp()
        self.ours = self.codec(self.cache)
        self.ids(self.ours)  # the database is filled and clean

    def ids(self, codec: Any) -> set[str]:
        with codec.look(self.dir) as unit:
            return {row["id"] for row in unit.everything().table("node")}

    def write(self) -> None:
        with self.codec(self.cache).change(self.dir) as unit:
            unit.put("node", [LATER])
            self.assertEqual(unit.keep(), ())

    def counted(self, work: Callable[[], Any]) -> tuple[int, int]:
        """(times the database was opened, times the sum of all its pages was taken) by `work`."""
        connect, fits = living.LivingDatabase._connect, living.fits
        with mock.patch.object(living.LivingDatabase, "_connect", autospec=True, side_effect=connect) as opened, \
                mock.patch.object(living, "fits", side_effect=fits) as summed:
            work()
        return opened.call_count, summed.call_count

    def test_three_looks_of_a_command_open_it_once(self) -> None:
        def looks() -> None:
            with one_opening.one_opening():
                for _ in range(3):
                    self.ids(self.ours)
        self.assertEqual(self.counted(looks), (1, 1))
        self.assertEqual(self.counted(lambda: [self.ids(self.ours) for _ in range(3)]), (3, 3))

    def test_what_another_wrote_meanwhile_is_seen_and_summed_again(self) -> None:
        with one_opening.one_opening():
            self.assertNotIn(LATER["id"], self.ids(self.ours))
            self.write()
            self.assertIn(LATER["id"], self.ids(self.ours))
            self.assertEqual(self.counted(lambda: self.ids(self.ours)), (0, 0))

    def test_files_that_changed_without_the_database_are_seen(self) -> None:
        with one_opening.one_opening():
            self.ids(self.ours)
            with self.codec(self.home / "elsewhere").change(self.dir) as unit:
                unit.put("node", [LATER])
                self.assertEqual(unit.keep(), ())
            self.assertIn(LATER["id"], self.ids(self.ours))

    def test_a_database_that_was_taken_away_is_not_read_on(self) -> None:
        with one_opening.one_opening():
            before = self.ids(self.ours)
            one_opening.let_go(self.cache / living.NAME)  # Windows takes no file away that is open
            for left in self.cache.glob(f"{living.NAME}*"):
                left.unlink()
            self.assertEqual(self.ids(self.ours), before)
            self.assertTrue((self.cache / living.NAME).is_file())

    def test_another_file_of_that_name_is_opened_anew(self) -> None:
        path, one, two = self.home / "x.db", (1, 1), (1, 2)
        connect = mock.Mock(side_effect=lambda: sqlite3.connect(":memory:"))
        for there, opened in (((one,) * 5, 1), ((one, one, two, two, two), 2), ((None,) * 6, 2), ((None, one, one, one), 2)):
            with self.subTest(there=there), one_opening.one_opening(), mock.patch.object(one_opening, "_file", side_effect=there):
                connect.reset_mock()
                for _ in range(2):
                    with one_opening.lent(path, "us", connect):
                        pass
                self.assertEqual(connect.call_count, opened)

    def test_a_look_inside_another_has_an_opening_of_its_own(self) -> None:
        with one_opening.one_opening(), self.ours.look(self.dir) as outer:
            other = threading.Thread(target=self.write)
            other.start()
            other.join()
            self.assertIn(LATER["id"], self.ids(self.ours))
            self.assertNotIn(LATER["id"], {row["id"] for row in outer.everything().table("node")})

    def test_the_rules_of_another_pack_have_an_opening_of_their_own(self) -> None:
        other = self.ours.checked_by(RowsFirst(lambda: self.cache, dataclasses.replace(PACK, raw_fingerprint="another")))
        with one_opening.one_opening():
            before = self.ids(self.ours)
            for codec, database in ((other, other._first.databases()[0]), (self.ours, self.ours._first.databases()[0])) * 2:
                self.assertEqual(self.ids(codec), before)
                with database.reading() as conn:
                    self.assertEqual(database.says(conn)[0], database.made_by)

    def test_what_is_known_of_a_state_goes_when_another_writes(self) -> None:
        with closing(sqlite3.connect(self.home / "x.db", isolation_level=None)) as ours, closing(sqlite3.connect(self.home / "x.db")) as other:
            opening = one_opening.Opening(ours)
            self.assertEqual([opening.is_as_before(), opening.is_as_before()], [False, True])
            opening.stamps, opening.whole = {}, True
            with other:
                other.execute("CREATE TABLE t (x)")
            self.assertFalse(opening.is_as_before())
            self.assertEqual((opening.stamps, opening.whole), (None, False))

    def test_after_cleaning_the_next_look_finds_it_up_to_date(self) -> None:
        with one_opening.one_opening():
            self.write()
            with self.codec(self.cache).change(self.dir) as unit:
                unit.take("node", [(LATER["id"],)])
                self.assertEqual(unit.keep(), ())
            with closing(sqlite3.connect(self.cache / living.NAME)) as conn, conn:  # as when somebody was still reading as it was written
                conn.execute("INSERT OR REPLACE INTO build_info (key, value) VALUES (?, '1')", (living.NOT_CLEAN,))
                living.put_sum(conn)
            self.assertNotIn(LATER["id"], self.ids(self.ours))
            self.assertEqual(self.counted(lambda: self.ids(self.ours)), (0, 0))

    def test_an_error_inside_a_look_leaves_nothing_open(self) -> None:
        with one_opening.one_opening():
            with self.assertRaises(KeyError), self.ours.look(self.dir):
                raise KeyError
            self.write()
            self.assertIn(LATER["id"], self.ids(self.ours))

    def test_another_thread_opens_it_for_itself(self) -> None:
        with one_opening.one_opening():
            before, seen = self.ids(self.ours), []

            def in_a_thread() -> None:
                thread = threading.Thread(target=contextvars.copy_context().run, args=(lambda: seen.append(self.ids(self.ours)),))
                thread.start()
                thread.join()
            self.assertEqual(self.counted(in_a_thread), (1, 1))  # this file, not the database in memory that serves without it
            self.assertEqual(seen, [before])

    def test_nothing_is_open_when_the_command_has_ended(self) -> None:
        with one_opening.one_opening():
            self.ids(self.ours)
            opening = next(iter(one_opening._mine().values()))
        with self.assertRaises(sqlite3.ProgrammingError):
            opening.conn.execute("SELECT 1")


if __name__ == "__main__":
    unittest.main()
