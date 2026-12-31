"""The ids of rows: no two rows of a knowledge base get the same."""

import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT)]

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from gungye_wiki.adapters.row_ids import RowIds  # noqa: E402
from gungye_wiki.domain import tsid  # noqa: E402

NOW = datetime(2026, 12, 24, 9, 0, 0, 123_000, tzinfo=timezone.utc)


def drawing(tail: int):
    return lambda count: tail.to_bytes(count, "big")


class TextTest(unittest.TestCase):
    def test_the_number_and_its_text_are_one_id(self) -> None:
        for value in (0, 1, 31, 32, tsid.made(NOW, 0), tsid.made(NOW, tsid.TAILS - 1), tsid.LARGEST):
            text = tsid.to_text(value)
            self.assertRegex(text, r"\A[0-7][0-9A-HJKMNP-TV-Z]{12}\Z")
            self.assertEqual((tsid.from_text(text), tsid.from_text(text.lower())), (value, value))
        self.assertEqual((tsid.to_text(0), tsid.to_text(tsid.LARGEST)), ("0" * 13, "7" + "Z" * 12))

    def test_letters_that_people_take_for_digits(self) -> None:
        self.assertEqual(tsid.from_text("OOOOOOOOOOOil"), tsid.from_text("0000000000011"))

    def test_what_is_no_id(self) -> None:
        for text in ("", "0" * 12, "0" * 14, "8" + "0" * 12, "0U" + "0" * 11, "000000000000 ", " 000000000000", "000000_000000", "+000000000000", "0" * 11 + "\u0661\u0661", "0" * 13 + "\n", "\u00df" * 6 + "0"):
            with self.subTest(text), self.assertRaises(ValueError):
                tsid.from_text(text)
        for value in (-1, tsid.LARGEST + 1):
            with self.subTest(value), self.assertRaises(ValueError):
                tsid.to_text(value)

    def test_texts_stand_in_the_order_of_time(self) -> None:
        values = [tsid.made(NOW + timedelta(milliseconds=n), tail) for n in range(40) for tail in (0, 7, tsid.TAILS - 1)]
        self.assertEqual(values, sorted(set(values)))
        self.assertEqual([tsid.to_text(v) for v in values], sorted(tsid.to_text(v) for v in values))
        self.assertEqual(tsid.time_of(tsid.made(NOW, 5)), NOW)

    def test_a_time_that_does_not_fit_is_refused(self) -> None:
        for when, tail in ((datetime(2019, 12, 31, tzinfo=timezone.utc), 0), (datetime(2100, 1, 1, tzinfo=timezone.utc), 0), (NOW, -1), (NOW, tsid.TAILS)):
            with self.subTest(when=when, tail=tail), self.assertRaises(ValueError):
                tsid.made(when, tail)


class NewIdsTest(unittest.TestCase):
    def test_many_in_one_millisecond_count_up(self) -> None:
        ids = RowIds(FixedClock(NOW), chance=drawing(41))
        self.assertEqual([ids.new() for _ in range(3)], [tsid.made(NOW, n) for n in (41, 42, 43)])

    def test_a_full_millisecond_goes_on_in_the_next(self) -> None:
        ids = RowIds(FixedClock(NOW), chance=drawing(tsid.TAILS - 1))
        self.assertEqual([ids.new(), ids.new()], [tsid.made(NOW, tsid.TAILS - 1), tsid.made(NOW + timedelta(milliseconds=1), 0)])

    def test_a_clock_that_goes_back_gives_no_used_id(self) -> None:
        clock, given = FixedClock(NOW), []
        ids = RowIds(clock)
        for moved in (0, 0, -3_600, -3_600, 0, 1):
            clock.set(NOW + timedelta(seconds=moved))
            given.append(ids.new())
        self.assertEqual(given, sorted(set(given)))

    def test_an_id_of_the_knowledge_base_is_not_given_again_after_a_new_start(self) -> None:
        ids = RowIds(FixedClock(NOW), {tsid.made(NOW, n) for n in (9, 10, 12)}, drawing(9))
        self.assertEqual([ids.new(), ids.new()], [tsid.made(NOW, 11), tsid.made(NOW, 13)])

    def test_one_far_ahead_does_not_draw_the_next_ones_after_it(self) -> None:
        ahead = tsid.made(NOW + timedelta(days=9_000), 1)
        self.assertEqual(RowIds(FixedClock(NOW), {ahead}, drawing(9)).new(), tsid.made(NOW, 9))

    def test_a_clock_of_years_ago_is_told(self) -> None:
        with self.assertRaisesRegex(ValueError, "clock"):
            RowIds(FixedClock(datetime(2021, 1, 1, tzinfo=timezone.utc))).new()

    def test_several_processes_at_once(self) -> None:
        code = (
            "import sys; sys.path.insert(0, sys.argv[1])\n"
            "from gungye_wiki.adapters.clock import SystemClock; from gungye_wiki.adapters.row_ids import RowIds\n"
            "ids = RowIds(SystemClock()); print('ready', flush=True); sys.stdin.readline()\n"
            "print(*(ids.new() for _ in range(5)))"
        )
        started = [subprocess.Popen([sys.executable, "-c", code, str(ROOT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) for _ in range(2)]
        for one in started:
            self.assertEqual(one.stdout.readline(), "ready\n")
        with ThreadPoolExecutor(2) as pool:
            said = [[int(n) for n in text.split()] for text in pool.map(lambda one: one.communicate("go\n")[0], started)]
        self.assertEqual([(one.returncode, len(ids)) for one, ids in zip(started, said)], [(0, 5)] * 2)
        for ids in said:
            self.assertEqual(ids, sorted(ids))
        self.assertEqual(len({one for ids in said for one in ids}), 10)


class FromKeyTest(unittest.TestCase):
    def test_every_computer_gives_the_same_id(self) -> None:
        # Written out: a change here gives rows that are already stored another id.
        given = tsid.from_key("edge", ("fn.code/a.py::f", "calls", "fn.code/a.py::g"))
        self.assertEqual((tsid.to_text(given), tsid.to_text(tsid.FIRST)), ("0QN5RQTRQ9T9W", "0SD0ZY8000000"))

    def test_two_branches_that_draw_the_same_rows_agree(self) -> None:
        keys = [(f"fn.code/a.py::f{n}",) for n in range(50)]
        here, there = RowIds(FixedClock(NOW)), RowIds(FixedClock(NOW + timedelta(days=3)))
        theirs = {key: there.from_key("node", key) for key in reversed(keys)}
        self.assertEqual({key: here.from_key("node", key) for key in keys}, theirs)

    def test_a_new_row_under_the_name_of_a_renamed_one_gets_another_id(self) -> None:
        kept = tsid.from_key("node", ("fn.code/a.py::f",))
        given = [RowIds(FixedClock(NOW), {kept}).from_key("node", ("fn.code/a.py::f",)) for _ in range(2)]
        self.assertNotEqual(given[0], kept)
        self.assertEqual(given[0], given[1])  # and two branches agree on it too

    def test_a_branch_that_does_not_know_the_renamed_row_gives_its_id_again(self) -> None:
        """So whoever joins two branches has to look for one id with two names."""
        renamed = RowIds(FixedClock(NOW)).from_key("node", ["fn.old"])
        self.assertEqual(RowIds(FixedClock(NOW)).from_key("node", ["fn.old"]), renamed)
        self.assertNotEqual(RowIds(FixedClock(NOW), taken={renamed}).from_key("node", ["fn.old"]), renamed)

    def test_the_same_key_twice_in_one_run(self) -> None:
        ids = RowIds(FixedClock(NOW))
        self.assertNotEqual(ids.from_key("node", ("a",)), ids.from_key("node", ("a",)))

    def test_another_table_or_key_gives_another_id(self) -> None:
        keys = (("edge", ("a", "b", "c")), ("node", ("a", "b", "c")), ("edge", ("a", "b|c")), ("edge", ("a|b", "c")), ("evidence", ("a", 1)), ("evidence", ("a", "1")))
        self.assertEqual(len({tsid.from_key(*one) for one in keys}), len(keys))

    def test_ids_from_a_key_stand_before_every_new_one(self) -> None:
        given = {tsid.from_key("chunk", (f"c{n}",)) for n in range(3)}
        self.assertEqual(len(given), 3)
        self.assertLess(max(given), RowIds(FixedClock(NOW)).new())
        self.assertIsNone(tsid.time_of(max(given)))


if __name__ == "__main__":
    unittest.main()
