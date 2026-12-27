"""The first search after a change says what a full check says: changed documents and rows."""

from __future__ import annotations

import json
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from first_search_case import GUIDE, FirstSearchCase  # noqa: E402
from living_codec import plant_rows, said_by_files  # noqa: E402


class FirstSearchRowsTest(FirstSearchCase):
    def test_a_document_with_a_recorded_revision(self) -> None:
        revisions = self.notes / ".revisions.json"
        revisions.write_text('{"door.md": "7"}', encoding="utf-8")
        self.index()
        self.same("indexed with a revision")
        self.assertIn('"revision":"7"', str(self.seen["full"]))
        revisions.write_text('{"door.md": "8"}', encoding="utf-8")
        self.same("same text, new revision")
        self.assertIn('"revision":"8"', str(self.seen["full"]))

    def test_every_kind_of_document_change(self) -> None:
        lamp = self.notes / "lamp.md"
        lamp.write_text("# lamp rule\n\nNew first paragraph.\n\n" + GUIDE.format("lamp").split("\n\n", 1)[1], encoding="utf-8")
        self.same("paragraph moved")
        (self.notes / ".revisions.json").write_text('{"door.md": "7"}', encoding="utf-8")
        self.same("revision list appeared")
        (self.notes / ".revisions.json").write_text('{"door.md": "8"}', encoding="utf-8")
        self.same("revision changed")
        (self.notes / "door.md").unlink()
        self.same("document deleted")
        self.assertIn("gone", self.stale())
        (self.notes / ".revisions.json").unlink()
        shutil.copy(lamp, self.notes / "door.md")
        self.same("other text under the old name")

    def test_changed_rows(self) -> None:
        dumps = str(self.kb / "dumps")
        rows = said_by_files(dumps).rows
        cited = rows.table("evidence")
        code = [e for e in cited if json.loads(e["locator_json"]).get("path") == "alpha.py"]
        self.assertGreater(len(code), 1)
        sha = json.loads(code[0]["anchor_json"])["sha256"]

        def planted(evidence: list[dict]) -> None:
            other = rows.copy()
            other.set_table("evidence", evidence)
            plant_rows(dumps, other)

        planted([{**e, "anchor_json": e["anchor_json"].replace(sha, "0" * 64)} for e in cited])
        self.same("evidence with another hash")
        self.assertIn("changed", self.stale())
        planted([e for e in cited if e != code[0]])
        self.same("evidence removed")
        planted(cited)
        self.same("evidence back")
        source = self.kb / "dumps" / "source.sql"
        source.write_text(source.read_text(encoding="utf-8").replace("'main'", "'HEAD'"), encoding="utf-8")
        few, all_of_them = self.same("source registered with another branch name")
        self.assertGreater(few, 0)


if __name__ == "__main__":
    unittest.main()
