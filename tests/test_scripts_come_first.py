"""Run without uv, a command takes the scripts folder of Gungye Wiki, not an installed package of that name."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import unittest
import venv
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own

TAKEN = "an installed package named scripts was taken"


class ScriptsComeFirstTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        place = cls.top / "python"
        venv.create(place, with_pip=False, symlinks=os.name != "nt")
        cls.python = str(place / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
        cls.bare = cls.top / "bare"  # a Python without the packages of uv.lock
        venv.create(cls.bare, with_pip=False, symlinks=os.name != "nt")
        site_packages = Path(sysconfig.get_path("purelib", "venv", vars={"base": str(place), "platbase": str(place)}))
        (site_packages / "scripts").mkdir()
        (site_packages / "scripts" / "__init__.py").write_text(f"raise RuntimeError({TAKEN!r})\n", encoding="utf-8")
        packages = dict.fromkeys(str(Path(importlib.util.find_spec(name).origin).parents[up]) for name, up in (("peewee", 0), ("pydantic", 1), ("yaml", 1)))
        (site_packages / "packages.pth").write_text("\n".join(packages) + "\n", encoding="utf-8")
        library = shutil.copytree(ROOT / "examples" / "town-library", cls.top / "library", ignore=shutil.ignore_patterns(".state", "kb.db*"))
        cls.kb = str(library / "kb")

    def run_python(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = {name: value for name, value in os.environ.items() if name != "PYTHONPATH"}
        return subprocess.run([self.python, "-B", *args], cwd=str(self.top), env=env, capture_output=True, text=True, encoding="utf-8")

    def test_the_other_package_is_there(self) -> None:
        done = self.run_python("-c", "import scripts")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(TAKEN, done.stderr)

    def test_help_and_a_question_take_our_folder(self) -> None:
        fetched = self.run_python(str(ROOT / "scripts" / "fetch.py"), "--kb", self.kb)  # query.py asks only a fetched KB
        self.assertEqual(fetched.returncode, 0, fetched.stderr)
        for command in ("query.py", "answer.py"):
            for args in (["--help"], ["opening hours", "--kb", self.kb]):
                with self.subTest(command=command, args=args[0]):
                    done = self.run_python(str(ROOT / "scripts" / command), *args)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertTrue(done.stdout)

    def test_a_python_without_the_packages_is_told_so_by_every_command(self) -> None:
        python = self.bare / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        scripts = sorted(p for p in (ROOT / "scripts").glob("*.py") if not p.name.startswith("_"))
        with ThreadPoolExecutor(4) as several:
            told = list(several.map(lambda script: subprocess.run(
                [str(python), "-B", str(script), "--help"], cwd=str(self.top), capture_output=True, text=True, encoding="utf-8"), scripts))
        for script, done in zip(scripts, told):
            with self.subTest(script.name):
                self.assertNotIn("Traceback", done.stderr)
                if done.returncode:
                    self.assertEqual(done.returncode, 3)
                    self.assertIn(f"uv run scripts/{script.name}", done.stderr)
        asked = subprocess.run([str(python), "-B", str(ROOT / "scripts" / "query.py"), "opening hours", "--kb", self.kb],
                               cwd=str(self.top), capture_output=True, text=True, encoding="utf-8")  # help may need no package, an answer does
        self.assertEqual(asked.returncode, 3, asked.stderr)
        self.assertNotIn("Traceback", asked.stderr)
        self.assertIn("uv run scripts/query.py", asked.stderr)


if __name__ == "__main__":
    unittest.main()
