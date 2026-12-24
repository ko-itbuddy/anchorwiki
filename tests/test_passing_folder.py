"""A command that is killed leaves no copy of a knowledge base behind: the next one that clears removes it."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from kagkit.adapters.cache import passing_folder
from scripts import add_source, init, query, update
from tests.test_peers import run

ROOT = Path(__file__).resolve().parents[1]
STAYS = """
import sys, time
sys.path.insert(0, sys.argv[1])
from kagkit.adapters.cache.passing_folder import make_folder
folder = make_folder(sys.argv[2])
(folder / "copy.txt").write_text("heron-word")
print(folder, flush=True)
time.sleep(60)
"""


class PassingFolderTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (self.top / "tmp").mkdir()
        self.enterContext(mock.patch.dict(
            os.environ, KAG_CONFIG_DIR=str(self.top / "c"), KAG_CACHE_DIR=str(self.top / "k"), TMPDIR=str(self.top / "tmp"), TEMP=str(self.top / "tmp"), TMP=str(self.top / "tmp")))
        self.enterContext(mock.patch.object(tempfile, "tempdir", str(self.top / "tmp")))

    def started(self, prefix: str = "kag-view-") -> tuple[subprocess.Popen[str], Path]:
        child = subprocess.Popen([sys.executable, "-B", "-c", STAYS, str(ROOT), prefix], stdout=subprocess.PIPE, text=True)
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        return child, Path(child.stdout.readline().strip())

    def end(self, child: subprocess.Popen[str]) -> None:
        child.send_signal(getattr(signal, "SIGKILL", signal.SIGTERM))
        child.wait()

    def test_a_killed_program_loses_its_folder_and_a_living_one_keeps_it(self) -> None:
        for prefix in passing_folder.PREFIXES:
            with self.subTest(prefix):
                (dead, left), (_, used) = self.started(prefix), self.started(prefix)
                self.end(dead)
                self.assertTrue(left.is_dir())
                self.assertTrue(passing_folder.remove_left())
                self.assertEqual((left.exists(), used.exists()), (False, True))

    def test_update_takes_the_deleted_text_out_of_what_a_killed_answer_left(self) -> None:
        kb, docs = self.top / "kb", self.top / "docs"
        docs.mkdir()
        (docs / "a.md").write_text("# Birds\n\nThe heron-word stands here.\n", encoding="utf-8")
        for command, *args in ((init, "--pack", str(ROOT / "packs/policy-docs")), (add_source, "docs", str(docs), "--kind", "doc"), (update,)):
            self.assertEqual(run(command, *args, "--kb", str(kb))[0], 0)
        child, _ = self.started()
        self.end(child)
        (docs / "a.md").write_text("# Birds\n\nNothing stands here.\n", encoding="utf-8")
        self.assertEqual(run(update, "--kb", str(kb))[0], 0)
        self.assertEqual([f for f in (self.top / "tmp").rglob("*") if f.is_file() and b"heron-word" in f.read_bytes()], [])

    def test_a_question_leaves_nothing(self) -> None:
        kb = self.top / "kb"
        run(init, "--pack", str(ROOT / "packs/policy-docs"), "--kb", str(kb))
        run(query, "x", "--kb", str(kb))
        self.assertEqual((list((self.top / "tmp").glob("kag-*")), list((self.top / "k" / "running").glob("*"))), ([], []))

    def test_a_folder_without_a_file_goes_after_a_day(self) -> None:
        new, old, other = (self.top / "tmp" / name for name in ("kag-view-new", "kag-view-old", "someone-else"))
        for folder in (new, old, other):
            folder.mkdir()
        for folder in (old, other):
            os.utime(folder, (time.time() - 90_000,) * 2)
        passing_folder.remove_left()
        self.assertEqual([f.exists() for f in (new, old, other)], [True, False, True])

    def test_a_file_that_names_another_folder_removes_nothing(self) -> None:
        kept = self.top / "kag-view-of-the-user"
        kept.mkdir()
        running = self.top / "k" / "running"
        running.mkdir(parents=True)
        (running / "kag-view-x.held").write_text(str(kept), encoding="utf-8")
        passing_folder.remove_left()
        self.assertTrue(kept.is_dir())


if __name__ == "__main__":
    unittest.main()
