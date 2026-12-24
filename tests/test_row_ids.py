"""The ids of rows: no two rows get the same, in any wiki and on any computer."""

import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT)]

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.clock import FixedClock  # noqa: E402
from kagkit.adapters.row_ids import RowIds, as_id, id_of_older_row  # noqa: E402

NOW = datetime(2026, 12, 24, 9, 0, 0, 123_000, tzinfo=timezone.utc)
KEY = ("fn.code/a.py::f", "calls", "fn.code/a.py::g")


def time_in(text: str) -> datetime:
    return datetime.fromtimestamp((UUID(text).int >> 80) / 1000, timezone.utc)


class RowIdsTest(unittest.TestCase):
    def test_the_published_form(self) -> None:
        made = RowIds(FixedClock(NOW)).next()
        self.assertEqual((UUID(made).version, UUID(made).variant, str(UUID(made))), (7, "specified in RFC 4122", made))
        self.assertAlmostEqual(time_in(made).timestamp(), NOW.timestamp(), places=3)

    def test_every_bit_stands_where_the_published_form_wants_it(self) -> None:
        ones, zeros = (RowIds(FixedClock(NOW), chance=lambda n, byte=byte: byte * n).next() for byte in (b"\xff", b"\x00"))
        time = f"{int(NOW.timestamp() * 1000):012x}"
        self.assertEqual(zeros, f"{time[:8]}-{time[8:]}-7000-8000-000000000000")
        self.assertEqual(ones, f"{time[:8]}-{time[8:]}-77ff-bfff-ffffffffffff")  # the first bit of the counter stays free

    def test_many_in_one_millisecond_grow(self) -> None:
        ids = RowIds(FixedClock(NOW))
        given = [ids.next() for _ in range(2_000)]
        self.assertEqual(given, sorted(set(given)))
        self.assertEqual({time_in(one) for one in given}, {time_in(given[0])})

    def test_a_full_counter_goes_on_in_the_next_millisecond(self) -> None:
        ids = RowIds(FixedClock(NOW))
        first = ids.next()
        ids._counter = (1 << 42) - 1
        second = ids.next()
        self.assertLess(first, second)
        self.assertEqual(time_in(second) - time_in(first), timedelta(milliseconds=1))

    def test_a_clock_that_goes_back_gives_no_smaller_id(self) -> None:
        clock, given = FixedClock(NOW), []
        ids = RowIds(clock)
        for moved in (0, 0, -3_600, -3_600, 0, 1):
            clock.set(NOW + timedelta(seconds=moved))
            given.append(ids.next())
        self.assertEqual(given, sorted(set(given)))

    def test_a_new_start_in_the_same_millisecond_gives_others(self) -> None:
        given = [RowIds(FixedClock(NOW)).next() for _ in range(2_000)]
        self.assertEqual(len(set(given)), 2_000)

    def test_several_processes_at_once(self) -> None:
        code = (
            "import sys; sys.path.insert(0, sys.argv[1])\n"
            "from kagkit.adapters.clock import SystemClock; from kagkit.adapters.row_ids import RowIds\n"
            "ids = RowIds(SystemClock()); print('ready', flush=True); sys.stdin.readline()\n"
            "print(*(ids.next() for _ in range(5000)))"
        )
        started = [subprocess.Popen([sys.executable, "-c", code, str(ROOT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) for _ in range(4)]
        for one in started:
            self.assertEqual(one.stdout.readline(), "ready\n")
        with ThreadPoolExecutor(4) as pool:
            said = [text.split() for text in pool.map(lambda one: one.communicate("go\n", timeout=60)[0], started)]
        self.assertEqual([(one.returncode, len(ids)) for one, ids in zip(started, said)], [(0, 5_000)] * 4)
        for ids in said:
            self.assertEqual(ids, sorted(ids))
        self.assertEqual(len({one for ids in said for one in ids}), 20_000)


class OlderRowsTest(unittest.TestCase):
    def test_every_computer_gives_the_same_id(self) -> None:
        # Written out: a change here gives every wiki that was already moved other ids.
        self.assertEqual(id_of_older_row("w1", "edge", KEY, NOW), "01a2a747-56fb-74f1-a7c3-89979e3c3e8c")

    def test_another_wiki_table_or_key_gives_another_id(self) -> None:
        given = {
            id_of_older_row(*one, NOW) for one in (
                ("w1", "edge", KEY), ("w2", "edge", KEY), ("w1", "node", KEY), ("w1", "edge", KEY[:2]),
                ("w1", "edge", ("a", "b|c")), ("w1", "edge", ("a|b", "c")), ("w1", "evidence", ("a", 1)), ("w1", "evidence", ("a", "1")),
            )}
        self.assertEqual(len(given), 8)

    def test_thousands_of_rows_of_one_moment(self) -> None:
        given = {id_of_older_row(wiki, "chunk", (f"c{n}",), NOW) for wiki in ("w1", "w2") for n in range(10_000)}
        self.assertEqual(len(given), 20_000)
        self.assertEqual({UUID(one).version for one in given}, {7})


class ReadingTest(unittest.TestCase):
    def test_what_is_an_id_and_what_is_none(self) -> None:
        made = RowIds(FixedClock(NOW)).next()
        self.assertEqual((as_id(made), as_id(made.upper())), (made, made))
        for text in ("", made[:-1], made + "0", made + "\n", "{" + made + "}", made.replace("-", ""), "urn:uuid:" + made, "fn.code/a.py::f", "9b2f0c1e-5d0b-4c57-8a51-2f3a5e6d7c80"):
            with self.subTest(text), self.assertRaises(ValueError):
                as_id(text)


if __name__ == "__main__":
    unittest.main()
