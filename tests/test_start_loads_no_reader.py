"""Starting a command loads no reader of sources: a command loads a reader when it builds it."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

import tests  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]

READERS = (
    "gungye_wiki.adapters.analyzer.python_ast",
    "gungye_wiki.adapters.analyzer.regex_rules",
    "gungye_wiki.adapters.call_graph",
    "gungye_wiki.application.db_schema_uc",
    "gungye_wiki.adapters.evidence.code_adapter",
    "gungye_wiki.adapters.route_map",
    "gungye_wiki.adapters.table_access",
    "gungye_wiki.domain.db_schema",
    "gungye_wiki.domain.extraction",
    "gungye_wiki.domain.route_map",
)

CHILD = """
import runpy, sys
sys.argv = [sys.argv[1], "--help"]
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
except SystemExit as done:
    if done.code:
        raise
print("\\n".join(sys.modules), file=sys.stderr)
"""


class StartTest(unittest.TestCase):
    def test_help_loads_no_reader(self) -> None:
        for script in ("query.py", "build.py"):
            with self.subTest(script=script):
                run = subprocess.run(
                    [sys.executable, "-c", CHILD, str(ROOT / "scripts" / script)],
                    capture_output=True, text=True, encoding="utf-8",
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                loaded = set(run.stderr.split())
                self.assertIn("scripts._wiring", loaded)
                self.assertEqual(sorted(m for m in loaded if any(m == r or m.startswith(r + ".") for r in READERS)), [])


if __name__ == "__main__":
    unittest.main()
