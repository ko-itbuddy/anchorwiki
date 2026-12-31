"""A question about many rows reads what checking found with as many reads as a question about few."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from gungye_wiki.application.findings import Found, Made  # noqa: E402
from gungye_wiki.application.wide_uc import search_wide  # noqa: E402
from gungye_wiki.application.wiki_reads import Wiki  # noqa: E402


class Counted:
    """Findings as a store gives them; counts how often it is read."""

    def __init__(self) -> None:
        self.reads = 0

    def write_findings(self, found) -> None:
        raise AssertionError("a question writes no findings")

    def findings(self, kind, keys=None):
        self.reads += 1
        return {}


class Store:
    """As much of a store as these questions ask."""

    def __init__(self, ids: list[str]) -> None:
        self.ids = ids

    def load_all(self):
        nodes = [{"id": i, "type": "function", "label": i} for i in self.ids]
        return SimpleNamespace(table=lambda name: nodes if name == "node" else [])

    def select_ids(self, sql, limit):
        return self.ids[:limit]

    def evidence(self, row_key):
        raise AssertionError("evidence is read for all rows at once")

    def evidence_of(self, row_keys):
        return {key: [{"row_key": key, "seq": 0}] for key in row_keys}


def wide(rows: int) -> int:
    found = Counted()
    store = Store([f"fn.a/x.py::f{n}" for n in range(rows)])
    view = SimpleNamespace(current=store, full=store, groups=None, stale=Found(found, "stale"), refuted=Found(found, "refuted"))
    pack = SimpleNamespace(rels={}, max_rows=200)
    search_wide(view, pack, "", "a question", ["word"], "SELECT id FROM node", include_stale=False, limit=rows)
    return found.reads


def standing(rows: int) -> int:
    found = Counted()
    newer = Found(found, "superseded")
    superseded = Made(lambda key: newer.get(key[0], {}).get(str(key[1])), lambda keys: newer.read(item for item, _ in keys))
    ids = [f"fn.a/x.py::f{n}" for n in range(rows)]
    wiki = Wiki(Store(ids), None, {}, {}, None, {}, Found(found, "refuted"), superseded, {})
    wiki.read_standing(ids)
    assert all(wiki.is_in_force(i) for i in ids)
    return found.reads


class ReadsAheadTest(unittest.TestCase):
    def test_the_wide_search_reads_as_often_for_many_rows_as_for_few(self) -> None:
        self.assertEqual(wide(10), wide(100))

    def test_what_is_in_force_is_read_as_often_for_many_rows_as_for_few(self) -> None:
        self.assertEqual(standing(10), standing(100))


if __name__ == "__main__":
    unittest.main()
