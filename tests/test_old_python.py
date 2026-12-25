"""Whoever has an older Python is told so in one sentence by every command, and gets no error of a file that it cannot load."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from scripts._python import python_too_old  # noqa: E402

COMMANDS = sorted(p for p in (ROOT / "scripts").glob("*.py") if not p.name.startswith("_"))
SAID = python_too_old((3, 9, 6))
SYSTEM = "/usr/bin/python3"

# Runs on any computer: it calls itself 3.9.6 and can load neither kagkit nor what came with 3.11.
AS_IF_OLD = """
import contextlib, io, json, runpy, sys
from pathlib import Path
told = {}
for name in ("kagkit", "tomllib", "scripts._output", "scripts._wiring"):
    sys.modules[name] = None
sys.version_info = (3, 9, 6, "final", 0)
for path, *args in json.loads(sys.argv[1]):
    sys.argv, out, err, code = [path, *args], io.StringIO(), io.StringIO(), 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            runpy.run_path(path, run_name="__main__")
        except SystemExit as end:
            code = end.code
        except BaseException as wrong:
            code = repr(wrong)
    told[" ".join([Path(path).stem, *args])] = [code, out.getvalue(), err.getvalue()]
print(json.dumps(told))
"""


class OldPythonTest(unittest.TestCase):
    def test_every_command_says_it_before_it_loads_anything(self) -> None:
        self.assertGreater(len(COMMANDS), 40)
        asked = [[str(p), "--help"] for p in COMMANDS if p.stem != "anc"] + [[str(ROOT / "scripts" / "anc.py"), *args] for args in (["ask", "a"], ["install", "java"], ["setup"])]
        done = subprocess.run([sys.executable, "-B", "-c", AS_IF_OLD, json.dumps(asked)], capture_output=True, text=True, check=False, timeout=120, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stderr)
        told = json.loads(done.stdout)
        self.assertEqual(len(told), len(asked))
        for what, (code, out, err) in told.items():
            with self.subTest(what):
                name = what.split()[0]
                self.assertEqual((code, out, err), (1, "", f"{SAID}\n" if name == "anc" else f"FAIL {name} {SAID}\n"))

    def test_the_file_that_judges_runs_on_an_older_one(self) -> None:
        text = (ROOT / "scripts" / "_python.py").read_text(encoding="utf-8")
        tree = ast.parse(text, feature_version=(3, 9))
        loaded = [ast.unparse(node) for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))]  # what runs before it judges
        self.assertEqual(loaded, ["from __future__ import annotations", "import sys", "from importlib.util import find_spec", "from pathlib import Path"])
        for command in COMMANDS:  # a file is read whole before its first line runs
            with self.subTest(command.name):
                ast.parse(command.read_text(encoding="utf-8"), feature_version=(3, 9))

    def test_with_an_older_one_of_this_computer(self) -> None:
        if not Path(SYSTEM).exists() or not subprocess.run([SYSTEM, "-c", "import sys; sys.exit(sys.version_info < (3, 11))"], check=False).returncode:
            self.skipTest("no older Python here")

        def run(command: Path, *args: str) -> subprocess.CompletedProcess[str]:
            return subprocess.run([SYSTEM, "-B", str(command), *args], capture_output=True, text=True, check=False, timeout=120, stdin=subprocess.DEVNULL)

        with ThreadPoolExecutor(3) as pool:
            for command, done in zip(COMMANDS, pool.map(lambda c: run(c, "--help"), COMMANDS)):
                with self.subTest(command.name):
                    self.assertEqual((done.returncode, len(done.stderr.splitlines())), (0, 0) if command.stem == "anc" else (1, 1), done.stderr[-300:])
        anc, doctor = ROOT / "scripts" / "anc.py", ROOT / "scripts" / "doctor.py"
        version = run(anc, "--version")
        self.assertEqual((version.returncode, version.stderr), (0, ""))
        for done in (run(anc, "doctor", "--json"), run(doctor, "--json")):
            self.assertEqual((done.returncode, json.loads(done.stdout)["ok"], len(done.stderr.splitlines())), (1, False, 1), done.stderr)


if __name__ == "__main__":
    unittest.main()
