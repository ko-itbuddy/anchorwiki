"""The place of an expected citation, and the wide search scored on calculated groups. All names are invented."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.application.eval_searches import GLOBAL, Shown  # noqa: E402
from gungye_wiki.application.eval_uc import _judged, parse_set, run_eval  # noqa: E402
from tests.test_groups_store import CLOCK, PACK, A, GroupCase  # noqa: E402


class ThePlaceOfACitation(unittest.TestCase):
    def judged(self, *wanted: str):
        return _judged({"question": "q", "expected_citations": list(wanted)}, Shown([], ["app:a.py:1", "app:b.py:2\napp:c.py:3", "app:a.py:9"]))

    def test_it_is_the_first_place_that_cites_it_and_the_last_of_several(self) -> None:
        self.assertEqual(self.judged("a.py"), (["cited"], "HIT, place 1", 1))
        self.assertEqual(self.judged("c.py", "a.py"), (["cited"], "HIT, place 2", 2))
        self.assertEqual(self.judged("a.py", "d.py"), ([], "MISS", 0))


class TheWideSearch(GroupCase):
    def test_a_row_has_the_rank_of_its_place(self) -> None:
        self.group()
        asked = parse_set("a.json", [{"question": "read", "expected": [A]}, {"question": "nobody", "expected": []}])
        score = run_eval(
            fs=LocalFS(ROOT), codec=self.codec, clock=CLOCK, pack=PACK, evidence_adapters={}, kb_dir=str(self.kb), dump_dir=self.dumps,
            sets=[asked], stores=lambda name: SqliteStore(str(self.kb / f"{name}.db")), search=GLOBAL, grouper="by-file")[0]
        self.assertEqual((score.places, score.aligned["first"], score.aligned["nothing"]), ((1, 0), 1, 1))


if __name__ == "__main__":
    unittest.main()
