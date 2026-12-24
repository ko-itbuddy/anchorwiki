"""From nothing to a wiki: the pack by its name, what is said when there is none, and how many rows lack words."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import sys
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from scripts import init  # noqa: E402
from tests.test_peers import PeersCase  # noqa: E402

class ElsewhereCase(PeersCase):
    def setUp(self) -> None:
        super().setUp()
        self.here = self.tmp / "work here"
        self.here.mkdir()
        self.enterContext(contextlib.chdir(self.here))


class TestPackByName(ElsewhereCase):
    def pack_of(self, kb: Path) -> str:
        return tomllib.loads((kb / "kb.toml").read_text(encoding="utf-8"))["pack"]

    def test_a_pack_of_the_program_by_its_name(self) -> None:
        self.ok(init, "--pack", "code-repo", "--kb", "kb")
        self.assertEqual(self.pack_of(self.here / "kb"), "packs/code-repo")

    def test_a_folder_of_the_user_with_that_name_wins(self) -> None:
        shutil.copytree(ROOT / "packs" / "code-repo", self.here / "code-repo")
        self.ok(init, "--pack", "code-repo", "--kb", "kb")
        self.assertEqual(self.pack_of(self.here / "kb"), "code-repo")
        self.assertTrue((self.here / "code-repo" / "pack.toml").is_file())

    def test_an_unknown_name_lists_the_packs_and_makes_nothing(self) -> None:
        packs = {path.parent.name: tomllib.loads(path.read_text(encoding="utf-8"))["description_ko"] for path in (ROOT / "packs").glob("*/pack.toml")}
        for name in ("?", "code"):
            said = self.refused(init, "--pack", name, "--kb", "kb")
            lines = said.splitlines()
            self.assertEqual(lines[0], f"FAIL init unknown pack: {name}")
            self.assertEqual(lines[1:], [f"  {pack}  {packs[pack]}" for pack in sorted(packs)])
            self.assertFalse((self.here / "kb").exists())

    def test_a_path_is_not_looked_for_among_the_packs(self) -> None:
        for name in ("../code-repo", "./code-repo", "x\\code-repo"):
            self.assertIn(f"unknown pack: {name}", self.refused(init, "--pack", name, "--kb", "kb"))
            self.assertFalse((self.here / "kb").exists())


if __name__ == "__main__":
    unittest.main()
