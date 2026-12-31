"""No test writes into the settings or the cache of whoever runs it."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import tests

ROOT = Path(__file__).resolve().parents[1]
WRITES = """import unittest
import tests
from gungye_wiki.adapters.cache._paths import default_cache_dir
from gungye_wiki.adapters.vcs.trust import add_to_own, trust_file
class T(unittest.TestCase):
    def test_it(self):
        add_to_own(trust_file(), "a line")
        default_cache_dir().mkdir()
"""


class TestOwnSettings(unittest.TestCase):
    def test_every_test_file_loads_the_package_that_sets_them(self) -> None:
        for path in sorted((ROOT / "tests").glob("test_*.py")):
            top = ast.parse(path.read_text(encoding="utf-8")).body
            loaded = {a.name for x in top if isinstance(x, ast.Import) for a in x.names} | {x.module or "" for x in top if isinstance(x, ast.ImportFrom)}
            with self.subTest(path.name):
                self.assertTrue(any(name.split(".")[0] == "tests" for name in loaded), "add `import tests` at the top of the file")

    def test_it_is_our_package(self) -> None:
        self.assertEqual(Path(str(tests.__file__)).resolve(), ROOT / "tests" / "__init__.py")

    def test_a_file_started_alone_leaves_the_users_folders_empty(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            top = Path(folder)
            (top / "test_writes.py").write_text(WRITES, encoding="utf-8")
            for given in ({}, {"GUNGYE_WIKI_CONFIG_DIR": str(top / "home" / "settings"), "GUNGYE_WIKI_CACHE_DIR": str(top / "home" / "cache")}):
                home = top / "home"
                home.mkdir(exist_ok=True)
                (top / "tmp").mkdir(exist_ok=True)
                env = {k: v for k, v in os.environ.items() if not k.startswith("GUNGYE_WIKI_")}
                env |= {"HOME": str(home), "USERPROFILE": str(home), "PYTHONPATH": str(ROOT), **dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(top / "tmp")), **given}
                with self.subTest(given=bool(given)):
                    done = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(top), "-p", "test_writes.py"], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8")
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertEqual([*home.rglob("*"), *(top / "tmp").iterdir()], [])


if __name__ == "__main__":
    unittest.main()
