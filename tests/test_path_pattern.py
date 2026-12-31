"""Which files the patterns of a pack mean, and which patterns are refused."""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.domain.pack_schema import lint_pack  # noqa: E402
from gungye_wiki.domain.path_pattern import fault_in, path_matches  # noqa: E402


class PathPatternTest(unittest.TestCase):
    def test_what_a_pattern_means(self) -> None:
        for pattern, meant, others in (
            ("*.py", ("a.py", "src/a.py", "src\\a.py", ".py"), ("a.pyc", "a.py\n", "a.PY")),
            ("src/*.py", ("src/a.py",), ("src/b/a.py", "a.py", "x/src/a.py")),
            ("src/**/*.py", ("src/a.py", "src/b/c/a.py"), ("a.py",)),
            ("**/*.py", ("a.py", "src/a.py"), ("a.md",)),
            ("src/*.{ts,tsx}", ("src/a.ts", "src/a.tsx"), ("src/a.t", "src/a.tsxx", "src/a.{ts,tsx}")),
            ("*.{md,{txt,rst}}", ("a.md", "b/a.rst"), ("a.py",)),
            ("{src,lib}/**", ("src/a", "lib/a/b"), ("bin/a",)),
            ("src/[ab].py", ("src/a.py", "src/b.py"), ("src/c.py", "src/ab.py")),
            ("[!a-c]?.py", ("dx.py",), ("ax.py", "d.py")),
            ("[]x].py", ("].py", "x.py"), ("a.py",)),
            ("a[!b]c", ("axc",), ("abc", "a/c")),
            ("app/[id]/page.tsx", ("app/[id]/page.tsx", "app/i/page.tsx"), ("app/id/page.tsx",)),
            ("app/{id}/page.vue", ("app/{id}/page.vue",), ("app/id/page.vue",)),
            ("a+(b).py", ("a+(b).py",), ("aab.py",)),
        ):
            for path in meant:
                self.assertTrue(path_matches(path, pattern), (pattern, path))
            for path in others:
                self.assertFalse(path_matches(path, pattern), (pattern, path))
            self.assertEqual(fault_in(pattern), "", pattern)

    def test_a_pattern_that_would_mean_something_else_is_refused(self) -> None:
        for pattern in ("", "src/[ab.py", "src/*.{ts,tsx", "src/a}.ts", "part{1..3}.md", "[]"):
            self.assertTrue(fault_in(pattern), pattern)

    def test_the_check_of_a_pack_names_the_rule_and_the_pattern(self) -> None:
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        self.assertEqual(lint_pack(pack), [])
        first = replace(pack.chunkers[0], globs=("src/[ab.py",))
        said = lint_pack(replace(pack, chunkers=(first, *pack.chunkers[1:])))
        self.assertEqual(said, [f"chunker {first.name!r}: the file pattern 'src/[ab.py' cannot be used: `[` has no `]`"])


if __name__ == "__main__":
    unittest.main()
