"""Findings are read by key, each once, and nobody walks through all of them by accident."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from gungye_wiki.adapters.store.findings_store import FindingsStore  # noqa: E402
from gungye_wiki.application.findings import Found, Made  # noqa: E402


def entry(number: int) -> dict[str, str]:
    """One stale citation as a command writes it: texts, under the names that the store has columns for."""
    said = dict.fromkeys(("id", "source", "locator", "status", "detail", "recorded", "current", "current_version"), "")
    return {**said, "seq": str(number)}


class Watched(FindingsStore):
    def __init__(self, path: str) -> None:
        super().__init__(path)
        self.asked: list = []

    def findings(self, kind, keys=None):
        self.asked.append(None if keys is None else sorted(keys))
        return super().findings(kind, keys)


class FindingsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "notes" / "findings.db"
        self.store = Watched(str(self.path))
        self.store.write_findings([("stale", "node:a", [entry(1)]), ("stale", "node:주문", [entry(2)]), ("refuted", "node:a", 1)])
        self.stale = Found(self.store, "stale")

    def test_each_key_is_read_once_and_many_together(self) -> None:
        self.stale.read(["node:a", "node:주문", "node:none"])
        self.assertEqual((self.stale["node:a"], self.stale.get("node:none"), "node:주문" in self.stale), ([entry(1)], None, True))
        self.assertEqual(self.store.asked, [["node:a", "node:none", "node:주문"]])
        self.assertNotIn(7, self.stale)

    def test_a_walk_through_all_is_refused(self) -> None:
        for walk in (list, len, bool, dict, lambda f: f.items() and list(f.items())):
            for one in (self.stale, Made(lambda key: 1)):
                with self.assertRaises(TypeError):
                    walk(one)

    def test_all_of_one_kind_only_by_its_name(self) -> None:
        self.assertEqual(self.stale.every(), {"node:a": [entry(1)], "node:주문": [entry(2)]})
        self.assertIn("node:a", self.stale)
        self.assertEqual(self.store.asked, [None])

    def test_a_value_is_worked_out_once(self) -> None:
        made: list = []
        words = Made(lambda key: made.append(key) or (key.upper() if key != "none" else None))
        self.assertEqual((words["a"], words["a"], words.get("none"), "none" in words), ("A", "A", None, False))
        self.assertEqual(made, ["a", "none"])

    def test_new_findings_take_the_place_of_the_old_ones_and_a_lookup_goes_through_the_key(self) -> None:
        self.store.write_findings([("stale", "node:b", [entry(3)])])
        self.assertEqual(self.store.findings("stale"), {"node:b": [entry(3)]})
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["findings.db"])
        with closing(sqlite3.connect(self.path)) as conn:
            plan = " ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN SELECT status FROM finding_stale WHERE row_key IN ('a', 'b')"))
        self.assertIn("SEARCH finding_stale USING", plan)
        self.assertIn("(row_key=?)", plan)


class OneReadTest(unittest.TestCase):
    def setUp(self) -> None:
        self.path = str(Path(self.enterContext(tempfile.TemporaryDirectory())) / "notes" / "findings.db")
        FindingsStore(self.path).write_findings([("stale", f"node:{n}", [entry(n)]) for n in range(300)])

    def test_the_file_is_opened_once_however_many_keys_are_asked(self) -> None:
        opened: list[object] = []
        real = sqlite3.connect
        with mock.patch.object(sqlite3, "connect", lambda place, *a, **k: (opened.append(place), real(place, *a, **k))[1]):
            found = Found(FindingsStore(self.path), "stale")
            self.assertEqual([found[f"node:{n}"] for n in range(300)], [[entry(n)] for n in range(300)])
        self.assertEqual([str(place) for place in opened if place != ":memory:"], [self.path])

    def test_a_file_put_in_its_place_is_read_anew(self) -> None:
        store = FindingsStore(self.path)
        self.assertEqual(store.findings("stale", ["node:1"]), {"node:1": [entry(1)]})
        FindingsStore(self.path).write_findings([("stale", "node:1", [entry(9)])])
        self.assertEqual(store.findings("stale", ["node:1", "node:2"]), {"node:1": [entry(9)]})


if __name__ == "__main__":
    unittest.main()
