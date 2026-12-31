"""Whatever git does to the SQL files, the kept database has the rows that one made anew from the files has."""

from __future__ import annotations

import random
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.adapters.store.import_files import FileImport
from tests.living_codec import LivingCodec
from tests.test_map_kb import run
from scripts import init

STEPS = ("write", "write", "take away", "bring back", "commit", "other branch", "merge", "by hand of another", "throw away")


class GitMovesTheRows(unittest.TestCase):
    def setUp(self) -> None:
        self.maxDiff = 2000
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        self.dumps = str(self.home / "kb" / "dumps")
        code, out, err = run(init.main, "--kb", str(self.home / "kb"), "--pack", "packs/code-repo")
        self.assertEqual(code, 0, out + err)
        self.kept, self.done, self.gone = LivingCodec(self.home / "kept"), set[str](), dict[str, dict]()
        self.write(self.kept, *range(0, 60, 2))
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-qm", "start")
        self.git("branch", "side")

    def git(self, *words: str, may_fail: bool = False) -> bool:
        done = subprocess.run(
            ["git", "-c", "user.name=n", "-c", "user.email=n@example.com", "-c", "commit.gpgsign=false", *words],
            cwd=self.home / "kb", capture_output=True, text=True, encoding="utf-8")
        self.assertTrue(done.returncode == 0 or may_fail, done.stdout + done.stderr)
        return done.returncode == 0

    def write(self, codec: LivingCodec, *numbers: int, phrase: str = "first") -> None:
        with codec.change(self.dumps) as unit:
            unit.put("concept", [{"key": f"c{n:03}", "phrase": f"{phrase} {n}", "confidence": "heuristic"} for n in numbers])
            self.assertEqual(unit.keep(), ())

    def step(self, r: random.Random, at: int) -> None:
        kind = r.choice(STEPS)
        if kind == "write":
            self.write(self.kept, r.randrange(60), phrase=f"step {at}")
        elif kind == "by hand of another":  # a program with another database on this machine
            self.write(LivingCodec(self.home / f"other{at}"), r.randrange(60), phrase=f"other {at}")
        elif kind == "take away":
            with self.kept.change(self.dumps) as unit:
                row = r.choice(unit.find("concept"))
                self.gone[row["key"]] = row
                unit.take("concept", [(row["key"],)])
                self.assertEqual(unit.keep(), ())
        elif kind == "bring back":
            if not self.gone:
                return
            with self.kept.change(self.dumps) as unit:
                unit.put("concept", [self.gone.popitem()[1]])
                self.assertEqual(unit.keep(), ())
        elif kind == "commit":
            self.git("add", "-A")
            if not self.git("commit", "-qm", f"step {at}", may_fail=True):
                return  # there was nothing to commit
        elif kind == "other branch":  # what is not committed goes along, or git refuses
            if not (self.git("switch", "-q", "side", may_fail=True) or self.git("switch", "-q", "main", may_fail=True)):
                return
        elif kind == "merge":
            if not (self.git("merge", "-q", "--no-edit", "side", may_fail=True) and self.git("merge", "-q", "--no-edit", "main", may_fail=True)):
                self.git("merge", "--abort", may_fail=True)
                return
        elif kind == "throw away":
            self.git("checkout", "-q", "--", ".")
        self.done.add(kind)

    def told(self, codec: LivingCodec) -> dict:
        with codec.look(self.dumps) as unit:
            return {"rows": unit.everything().to_dict(), "numbers": unit.uids(), "times": unit.times(), "state": unit.mark(), "refused": unit.refused()}

    def test_random_steps(self) -> None:
        ways: list[str] = []
        bring_up = FileImport.bring_up

        def seen(way: FileImport) -> str:
            ways.append(bring_up(way))
            return ways[-1]

        for seed in range(3):
            r = random.Random(seed)
            for at in range(14):
                before = set(self.done)
                self.step(r, at)
                with mock.patch.object(FileImport, "bring_up", seen):
                    kept = self.told(self.kept)
                fresh = self.told(LivingCodec(self.home / f"fresh{seed}-{at}"))
                for part in fresh:
                    self.assertEqual(kept[part], fresh[part], f"seed {seed}, step {at}, {self.done - before}: {part}")
        self.assertEqual(self.done, set(STEPS), "every kind of step took place")
        self.assertIn("changed", ways)
        self.assertNotIn("whole", ways, "only what changed goes in")


if __name__ == "__main__":
    unittest.main()
