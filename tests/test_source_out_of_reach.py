"""A source whose folder cannot be read now loses no passage, and the other sources are answered from as before."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kagkit.adapters.codec.sqldump import SqlDumpCodec
from scripts import add_source, answer, check, fetch, ingest, init, query, sync, update
from tests.test_peers import run

ROOT = Path(__file__).resolve().parents[1]
CLOSED = "this computer does not allow opening its folder"
EMPTY = "its folder is empty now"


class OutOfReachTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, {"KAG_CONFIG_DIR": str(self.top / "config"), "KAG_CACHE_DIR": str(self.top / "cache")}))
        self.kb, self.plan, self.tea = self.top / "kb", self.top / "docs" / "plan", self.top / "tea"
        (self.plan / "sub").mkdir(parents=True)
        self.tea.mkdir()
        (self.plan / "crane.md").write_text("# Crane\n\nThe crane arrives in May.\n", encoding="utf-8")
        (self.plan / "sub" / "dock.md").write_text("# Dock\n\nThe dock is painted.\n", encoding="utf-8")
        (self.tea / "tea.md").write_text("# Tea\n\nTea is at four in the garden.\n", encoding="utf-8")
        self.do(init, 0, "--pack", str(ROOT / "packs" / "code-repo"), "--name", "t", "--visibility", "private")
        self.do(add_source, 0, "plan", str(self.plan), "--kind", "doc")
        self.do(add_source, 0, "tea", str(self.tea), "--kind", "doc")
        self.do(update, 0)
        self.assertEqual(self.passages(), {"plan": 2, "tea": 1})

    def do(self, command, code: int, *args: str) -> str:
        got, said = run(command, *args, "--kb", str(self.kb))
        self.assertEqual(got, code, said)
        self.assertNotIn("Errno", said)
        return said

    def passages(self) -> dict[str, int]:
        found: dict[str, int] = {}
        for piece in SqlDumpCodec("sqldump-3").read(str(self.kb / "dumps")).table("chunk"):
            found[piece["source"]] = found.get(piece["source"], 0) + 1
        return found

    def shut(self, place: Path, mode: int) -> None:
        if not hasattr(os, "geteuid") or os.geteuid() == 0:
            self.skipTest("the rights of a folder keep nobody out here")
        place.chmod(mode)
        self.addCleanup(place.chmod, 0o755)

    def nothing_is_lost(self, why: str) -> None:
        """What looks at the sources says which one it could not read; no run drops what was read before."""
        self.assertRegex(self.do(fetch, 1), rf"plan.*{why}")
        for command, code in ((ingest, 1), (update, 4)):
            with self.subTest(command=command.__name__):
                said = self.do(command, code)
                self.assertIn("plan", said)
                self.assertEqual(self.passages(), {"plan": 2, "tea": 1})
        self.assertRegex(said, rf"plan.*{why}")

    def the_other_is_answered(self) -> None:
        for command in (query, answer):
            for mode in ("manual", "always"):
                with self.subTest(command=command.__name__, sync=mode):
                    self.assertIn("four in the garden", self.do(command, 0, "tea crane", "--sync", mode))

    def test_a_folder_above_is_closed(self) -> None:
        for mode in (0o400, 0):
            self.shut(self.plan.parent, mode)
            self.the_other_is_answered()
            self.assertRegex(self.do(query, 0, "crane"), rf"not read: plan \({CLOSED}")
        self.assertRegex(self.do(check, 1), rf"plan.*{CLOSED}")
        self.assertRegex(self.do(sync, 4, "plan"), rf"plan.*{CLOSED}")
        self.nothing_is_lost(CLOSED)

    def test_the_folder_may_only_be_entered(self) -> None:
        """Its files are found by their names, so what is stored can still be compared; what is new in it cannot be seen."""
        self.shut(self.plan, 0o111)
        self.the_other_is_answered()
        self.assertIn("The crane arrives in May", self.do(query, 0, "crane"))
        self.nothing_is_lost(CLOSED)

    def test_the_folder_is_there_and_emptied(self) -> None:
        for name in ("crane.md", "sub"):
            (self.plan / name).rename(self.top / name)
        self.the_other_is_answered()
        said = self.do(query, 0, "crane")
        self.assertIn("not read: plan", said)
        self.assertNotIn("The crane arrives in May", said)
        self.assertRegex(self.do(check, 0), rf"WARN source 'plan' was not checked: {EMPTY}.* 2 passage\(s\)")
        self.nothing_is_lost(EMPTY)

        for name in ("crane.md", "sub"):
            (self.top / name).rename(self.plan / name)
        (self.plan / "crane.md").write_text("# Crane\n\nThe crane arrives in June.\n", encoding="utf-8")
        self.do(update, 0)
        self.assertIn("The crane arrives in June", self.do(query, 0, "crane"))

    def test_one_file_that_is_left_shows_that_the_folder_is_there(self) -> None:
        (self.plan / "crane.md").unlink()
        self.do(update, 0)
        self.assertEqual(self.passages(), {"plan": 1, "tea": 1})

    def test_who_deleted_all_files_for_good_gets_the_passages_out_as_it_is_said(self) -> None:
        for file in (self.plan / "crane.md", self.plan / "sub" / "dock.md"):
            file.unlink()
        (self.plan / "sub").rmdir()
        self.assertIn("put any file there, an empty one too, and run update.py", self.do(update, 4))
        (self.plan / "empty.txt").touch()
        self.do(update, 1)  # a source of text without text
        self.assertEqual(self.passages(), {"tea": 1})

    def test_an_empty_folder_that_never_gave_anything_is_read(self) -> None:
        (self.top / "new").mkdir()
        self.do(add_source, 0, "new", str(self.top / "new"), "--kind", "doc")
        self.assertNotIn(EMPTY, self.do(fetch, 0))


if __name__ == "__main__":
    unittest.main()
