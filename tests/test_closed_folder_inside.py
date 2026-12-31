"""A folder inside a source that this user may not open is not gone: what was read from it stays, and it is named."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gungye_wiki.adapters.vcs.none_vcs import NoneVersionControl
from gungye_wiki.domain.model import Source
from scripts import add_source, build, fetch, ingest, init, update
from tests.closed_here import CLOSES_FOLDERS, NEVER_CLOSED, open_again, shut
from tests.living_codec import passages_here
from tests.test_peers import run

ROOT = Path(__file__).resolve().parents[1]
NOT_ALLOWED = "does not allow opening"


@unittest.skipUnless(CLOSES_FOLDERS, NEVER_CLOSED)
class ClosedFolderInsideTest(unittest.TestCase):
    def setUp(self) -> None:
        top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(top / "c"), GUNGYE_WIKI_CACHE_DIR=str(top / "k")))
        self.docs, self.inner, self.kb = top / "docs", top / "docs" / "inner", top / "kb"
        (self.inner / "deep").mkdir(parents=True)
        self.write("open.md", "Ten days a year are holidays.")
        self.write("inner/shut.md", "The wheel turns to the left.")
        self.write("inner/deep/low.md", "The lamp shines at night.")
        self.write("inner-court.md", "The court has four trees.")
        for command, *args in ((init, "--pack", str(ROOT / "packs/policy-docs")), (add_source, "docs", str(self.docs), "--kind", "doc"), (fetch,), (ingest,), (build,)):
            self.assertEqual(self.run_it(command, *args)[0], 0)

    def write(self, name: str, text: str) -> None:
        (self.docs / name).write_text(f"# Rules\n\n{text}\n", encoding="utf-8")

    def run_it(self, command, *args: str) -> tuple[int, str]:
        done = run(command, *args, "--kb", str(self.kb))
        return done[0], "".join(map(str, done[1:]))

    def close(self) -> None:
        shut(self.inner)
        self.addCleanup(open_again, self.inner)

    def pieces(self) -> str:
        return passages_here(self.kb)

    def test_ingest_keeps_what_was_read_and_names_the_folder(self) -> None:
        before = self.pieces()
        self.close()
        for only_the_names in (False, True) if os.name != "nt" else (False,):  # a folder of Windows has no such half
            with self.subTest(only_the_names=only_the_names):
                if only_the_names:
                    self.inner.chmod(0o400)
                code, out = self.run_it(ingest)
                self.assertEqual((code, self.pieces()), (1, before), out)
                self.assertIn("inner/", out)
                self.assertIn(NOT_ALLOWED, out)
                self.assertNotIn("left this knowledge base", out)

    def test_the_rest_of_the_source_is_read_as_always(self) -> None:
        self.write("open.md", "Twelve days a year are holidays.")
        (self.docs / "inner-court.md").unlink()  # its name only begins like that of the closed folder
        self.close()
        self.assertEqual(self.run_it(ingest)[0], 1)
        now = self.pieces()
        for text, there in (("Twelve days", True), ("Ten days", False), ("four trees", False), ("wheel turns", True), ("lamp shines", True)):
            self.assertEqual(text in now, there, text)

    def test_update_keeps_them_too_and_reads_again_when_it_is_open(self) -> None:
        self.close()
        self.write("open.md", "Twelve days a year are holidays.")
        code, out = self.run_it(update)
        self.assertEqual(code, 1, out)
        self.assertIn("inner/", out)
        self.assertIn("wheel turns", self.pieces())
        open_again(self.inner)
        (self.inner / "shut.md").unlink()
        self.run_it(update)
        self.assertNotIn("wheel turns", self.pieces())
        self.assertIn("lamp shines", self.pieces())

    def test_a_closed_folder_is_another_state_than_one_without_files(self) -> None:
        vcs, src = NoneVersionControl(), Source("docs", "doc", str(self.docs), "")
        self.close()
        closed = vcs.head(src)
        open_again(self.inner)
        for file in (self.inner / "shut.md", self.inner / "deep" / "low.md"):
            file.unlink()
        self.assertNotEqual(vcs.head(src), closed)


if __name__ == "__main__":
    unittest.main()
