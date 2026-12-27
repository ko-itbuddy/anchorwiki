"""With --relations, `relations` of the JSON has the relations of every item of the answer; without it the output is the same."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from scripts import query  # noqa: E402
from tests.test_map_kb import run as run_script  # noqa: E402

LIST = ("--type", "article", "--json")


class RelationsOfEveryItemTest(unittest.TestCase):
    def setUp(self) -> None:
        top = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, top, True)
        shutil.copytree(ROOT / "examples" / "town-library", top / "library")
        self.kb = str(top / "library" / "kb")

    def ask(self, *args: str) -> dict:
        code, out, err = run_script(query.main, "--kb", self.kb, *args)
        self.assertEqual(code, 0, out + err)
        said = json.loads(out)
        for when in ("answered_at", "sync"):  # what the hour and the first reading of a source say
            said.pop(when)
        return said

    def test_each_item_has_its_relations_with_direction_other_end_and_place(self) -> None:
        plain, full = self.ask(*LIST), self.ask(*LIST, "--relations")
        self.assertEqual(plain["relations"], [])
        self.assertEqual([one["id"] for one in full["relations"]], [fact["id"] for fact in full["facts"]])
        self.assertEqual({**full, "relations": []}, plain)
        for one in full["relations"]:
            for group in one["groups"]:
                self.assertIn(group["direction"], ("in", "out", "both"))
                self.assertEqual(group["total"], group["shown"], group)  # nothing of this example is left out
                for item in group["items"]:
                    self.assertTrue(item["id"] and item["place"], item)

    def test_it_goes_with_json_only(self) -> None:
        for args in (("--type", "article", "--relations"), ("--deleted", "--json", "--relations")):
            code, _, err = run_script(query.main, "--kb", self.kb, *args)
            self.assertEqual(code, 2, args)
            self.assertIn("--relations", err)


if __name__ == "__main__":
    unittest.main()
