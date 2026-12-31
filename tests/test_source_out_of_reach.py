"""A source whose folder cannot be read now loses no passage, and the other sources are answered from as before."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.living_codec import WikiCodec
from gungye_wiki.adapters.own_source import folders_of
from scripts import add_source, answer, check, clear_old_text, delete, fetch, ingest, init, query, sync, update
from tests import in_program
from tests.test_peers import run

ROOT = Path(__file__).resolve().parents[1]
CLOSED = "this computer does not allow opening its folder"
EMPTY = "its folder is empty now"


class OutOfReachTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, {"GUNGYE_WIKI_CONFIG_DIR": str(self.top / "config"), "GUNGYE_WIKI_CACHE_DIR": str(self.top / "cache")}))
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
        self.no_stop_by_accident(said)
        return said

    def no_stop_by_accident(self, said: str) -> None:
        for word in ("Errno", "Traceback", "Permission denied", "PermissionError"):  # these end with 1 too
            self.assertNotIn(word, said)

    def passages(self) -> dict[str, int]:
        found: dict[str, int] = {}
        for piece in WikiCodec().read(str(self.kb / "dumps")).table("chunk"):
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
        for command, code in ((ingest, 4), (update, 4)):
            with self.subTest(command=command.__name__):
                said = self.do(command, code)
                self.assertRegex(said, rf"plan.*{why}")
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

    def test_no_command_stops_by_accident_below_a_closed_folder(self) -> None:
        """Each as people start it, with a source of text, one of code in git and a link that lies in the closed folder."""
        code = self.plan.parent / "code"
        code.mkdir()
        (code / "crane.py").write_text("def crane_arrives(day):\n    return day\n", encoding="utf-8")
        for step in (("init", "-q"), ("add", "-A"), ("commit", "-qm", "x")):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *step], cwd=code, check=True)
        far = self.top / "far"  # a folder of its own: what `tea` reads is read once
        far.mkdir()
        (far / "boat.md").write_text("# Boat\n\nThe boat is at the far shore.\n", encoding="utf-8")
        (self.plan.parent / "link").symlink_to(far)
        self.do(add_source, 0, "code", str(code), "--kind", "code")
        self.do(add_source, 0, "linked", str(self.plan.parent / "link"), "--kind", "doc")
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as toml:
            toml.write('\n[fallback_ok]\ncode = "invented code"\n')
        run(update, "--kb", str(self.kb))
        for mode in (0, 0o400):
            self.shut(self.plan.parent, mode)
            for script, *args in (
                ("query", "crane"), ("answer", "crane"), ("check",), ("doctor",), ("fetch",), ("sync", "plan"), ("sync",), ("ingest",),
                ("extract",), ("extract", "--source", "code"), ("map", "--servers", "off"), ("map", "--source", "code", "--servers", "off"),
                ("refresh",), ("ddl",), ("group",), ("build",), ("peers", "list"), ("cache", "prune"), ("update",),
            ):
                with self.subTest(script=script, args=args, mode=oct(mode)):
                    done = in_program.start(script, [*args, "--kb", str(self.kb)])
                    self.no_stop_by_accident(done.stdout + done.stderr)

    def test_where_a_fact_comes_from_is_asked_without_the_closed_source(self) -> None:
        """check.py asks this when the KB does not say who may read it and another one on this computer is private."""
        sources = [{"name": "plan", "location": str(self.plan)}, {"name": "tea", "location": str(self.tea)}]
        self.assertEqual(sorted(folders_of(self.kb, sources)), ["plan", "tea"])
        for mode in (0o400, 0):
            self.shut(self.plan.parent, mode)
            self.assertEqual(sorted(folders_of(self.kb, sources)), ["tea"])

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
        said = self.do(update, 4)
        self.assertIn("scripts/clear_old_text.py --source plan --source-is-empty --kb", said)
        self.assertEqual(self.passages(), {"plan": 2, "tea": 1}, "nothing goes by itself")
        clear = ("--source", "plan", "--source-is-empty", "--apply")
        said = self.do(clear_old_text, 1, *clear)  # the rows of the documents hold a sentence of them
        self.assertIn("delete them (delete.py) and take the text of the deletion out as well (delete.py --purge)", said)
        self.assertEqual(self.passages(), {"plan": 2, "tea": 1}, "only the old passages tell what to look for")
        for document in ("node:document.plan/crane.md", "node:document.plan/sub/dock.md"):
            self.assertIn(f"  {document} (drawn by", said)
            self.do(delete, 0, document, "--reason", "its file is gone", "--apply")
            self.do(delete, 0, "--purge", document, "--apply")
        self.do(clear_old_text, 0, *clear)
        self.assertEqual(self.passages(), {"tea": 1})

    def test_an_empty_folder_that_never_gave_anything_is_read(self) -> None:
        (self.top / "new").mkdir()
        self.do(add_source, 0, "new", str(self.top / "new"), "--kind", "doc")
        self.assertNotIn(EMPTY, self.do(fetch, 0))


if __name__ == "__main__":
    unittest.main()
