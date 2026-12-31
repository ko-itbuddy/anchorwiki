"""Measure the same public sets on each committed example and after update."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gungye_wiki.adapters.vcs.git_env import git_env
from scripts import eval as eval_script
from scripts import update
from tests.test_peers import run

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SETS = ("eval.json", "eval.dev.json")  # eval.blind.json is never read by a test: once read it measures nothing
CHECKED = ("shop", "town-library")


class MeasurementOrderTest(unittest.TestCase):
    def test_outer_git_paths_never_reach_the_copy(self) -> None:
        top = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (top / "sample").mkdir()
        outer = {name: str(top / name) for name in (
            "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
            "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        )}
        seen: list[dict[str, str]] = []

        def capture(*args: object, **kwargs: object) -> tuple[int, str]:
            seen.append(dict(os.environ))
            return 0, ""

        with mock.patch.dict(os.environ, outer), mock.patch(__name__ + ".EXAMPLES", top), \
                mock.patch.object(subprocess, "run", side_effect=capture), mock.patch(__name__ + ".run", side_effect=capture):
            case = ExampleFloorsTest()
            try:
                case.meets_its_floors("sample")
            finally:
                case.doCleanups()
            self.assertEqual(len(seen), 6)
            for env in seen:
                self.assertFalse(outer.keys() & env.keys())
            for name, path in outer.items():
                self.assertEqual(os.environ[name], path)
                self.assertFalse(Path(path).exists())

    def test_each_copy_is_measured_before_and_after_update(self) -> None:
        top = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in CHECKED:
            (top / name).mkdir()
            (top / name / "sample.txt").write_text("sample", encoding="utf-8")
        with mock.patch(__name__ + ".EXAMPLES", top), mock.patch(__name__ + ".run", return_value=(0, "")) as calls:
            for example in CHECKED:
                case = ExampleFloorsTest()
                self.addCleanup(case.doCleanups)
                case.meets_its_floors(example)
                self.assertEqual([c.args[0].__name__ for c in calls.call_args_list], ["scripts.eval", "scripts.update", "scripts.eval"])
                self.assertEqual(calls.call_args_list[0], calls.call_args_list[-1])
                copy = Path(calls.call_args_list[0].args[2]).parent
                self.assertTrue((copy / ".git").is_dir())
                self.assertEqual(subprocess.check_output(["git", "show", "HEAD:sample.txt"], cwd=copy), b"sample")
                calls.reset_mock()


class ExampleFloorsTest(unittest.TestCase):
    def meets_its_floors(self, example: str) -> None:
        """eval.py with the sources on a copy, so that the folder of the example is not written."""
        top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, {
            **git_env(),
            "GUNGYE_WIKI_CONFIG_DIR": str(top / "config"), "GUNGYE_WIKI_CACHE_DIR": str(top / "cache"),
            "GIT_CONFIG_GLOBAL": str(top / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
        }, clear=True))
        copy = top / example
        shutil.copytree(EXAMPLES / example, copy, ignore=shutil.ignore_patterns("kb.db*", ".state", "eval.blind.json"))
        for args in (("init", "-q", "-b", "main"), ("add", "-A"),
                     ("-c", "user.name=Example", "-c", "user.email=reader@example.org", "-c", "commit.gpgsign=false", "commit", "-qm", "init")):
            subprocess.run(["git", *args], cwd=copy, check=True)
        sets = [word for name in SETS for word in ("--eval", str(copy / name))]
        kb = ("--kb", str(copy / "kb"))
        with self.subTest(state="committed"):
            code, said = run(eval_script, *kb, *sets)
            self.assertEqual(code, 0, said)
        code, said = run(update, *kb)
        self.assertEqual(code, 0, said)
        with self.subTest(state="updated"):
            code, said = run(eval_script, *kb, *sets)
            self.assertEqual(code, 0, said)

    def test_shop(self) -> None:
        self.meets_its_floors("shop")

    def test_town_library(self) -> None:
        self.meets_its_floors("town-library")

    def test_no_example_with_a_set_is_left_out(self) -> None:
        self.assertEqual(sorted({path.parent.name for name in SETS for path in EXAMPLES.glob(f"*/{name}")}), list(CHECKED))


if __name__ == "__main__":
    unittest.main()
