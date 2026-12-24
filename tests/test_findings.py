"""Findings are read by key, each once, and nobody walks through all of them by accident."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.adapters.store.findings_store import FindingsStore  # noqa: E402
from kagkit.application.findings import Found, Made  # noqa: E402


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
        self.store.write_findings([("stale", "node:a", [{"seq": 1}]), ("stale", "node:주문", []), ("refuted", "node:a", 1)])
        self.stale = Found(self.store, "stale")

    def test_each_key_is_read_once_and_many_together(self) -> None:
        self.stale.read(["node:a", "node:주문", "node:none"])
        self.assertEqual((self.stale["node:a"], self.stale.get("node:none"), "node:주문" in self.stale), ([{"seq": 1}], None, True))
        self.assertEqual(self.store.asked, [["node:a", "node:none", "node:주문"]])
        self.assertNotIn(7, self.stale)

    def test_a_walk_through_all_is_refused(self) -> None:
        for walk in (list, len, bool, dict, lambda f: f.items() and list(f.items())):
            for one in (self.stale, Made(lambda key: 1)):
                with self.assertRaises(TypeError):
                    walk(one)

    def test_all_of_one_kind_only_by_its_name(self) -> None:
        self.assertEqual(self.stale.every(), {"node:a": [{"seq": 1}], "node:주문": []})
        self.assertIn("node:a", self.stale)
        self.assertEqual(self.store.asked, [None])

    def test_a_value_is_worked_out_once(self) -> None:
        made: list = []
        words = Made(lambda key: made.append(key) or (key.upper() if key != "none" else None))
        self.assertEqual((words["a"], words["a"], words.get("none"), "none" in words), ("A", "A", None, False))
        self.assertEqual(made, ["a", "none"])

    def test_new_findings_take_the_place_of_the_old_ones_and_a_lookup_goes_through_the_key(self) -> None:
        self.store.write_findings([("stale", "node:b", [])])
        self.assertEqual(self.store.findings("stale"), {"node:b": []})
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["findings.db"])
        with closing(sqlite3.connect(self.path)) as conn:
            plan = " ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN SELECT said FROM finding WHERE kind = 'x' AND key IN (SELECT value FROM json_each('[]'))"))
        self.assertIn("SEARCH finding USING PRIMARY KEY (kind=? AND key=?)", plan)


if __name__ == "__main__":
    unittest.main()
