"""The names that the scripts inside a Vue template give a meaning of their own."""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.call_graph.vue import _declared  # noqa: E402

LONG = """
import sys
from kagkit.adapters.call_graph.vue import _declared
_declared('<a @x="' + (sys.argv[1] * 1_000_000)[:1_000_000] + '">')
"""


class VueNamesTest(unittest.TestCase):
    def test_every_form_of_a_parameter(self) -> None:
        for script, names in {
            "(a, b) => a": {"a", "b"}, "$x => $x": {"$x"}, "async one  => one": {"one"}, "function (a, b) { }": {"a", "b"},
            "function named(a) { }": {"a"}, "function f() { return function g(c) { } }": {"c"}, "let q = 1; const r = 2": {"q", "r"},
            "x => y => x": {"x", "y"}, "save(item)": set(), "a >= b": set(),
        }.items():
            with self.subTest(script):
                self.assertEqual(_declared(f'<a @x="{script}">'), names)

    def test_a_long_line_ends(self) -> None:
        for part in ("a", "function ", "function$", "(a ", "let ", "a ="):
            with self.subTest(part):
                done = subprocess.run([sys.executable, "-c", LONG, part], cwd=ROOT, timeout=20, check=False)
                self.assertEqual(done.returncode, 0)


if __name__ == "__main__":
    unittest.main()
