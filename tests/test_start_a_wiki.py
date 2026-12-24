"""From nothing to a wiki: the pack by its name, what is said when there is none, and how many rows lack words."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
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
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from scripts import check, init, query, words  # noqa: E402
from tests.test_peers import PeersCase, run  # noqa: E402

NO_WIKI = "there is no knowledge base in"
TO_MAKE = "uv run scripts/init.py "


def command_in(said: str) -> list[str]:
    """The arguments of the command that a message ends with, a pack filled in."""
    line = next(line for line in said.splitlines() if TO_MAKE in line)
    command = line.split(TO_MAKE, 1)[1].removesuffix(" (in PowerShell)")
    return shlex.split(command.replace("<pack>", "code-repo"))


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


class TestNoWikiYet(ElsewhereCase):
    def test_reading_the_settings_of_no_wiki(self) -> None:
        for folder in (self.here / "nokb", self.here):
            with self.assertRaises(FileNotFoundError) as caught:
                LocalFS(ROOT).read_kb_config(str(folder))
            self.assertIn(f"{NO_WIKI} {folder}: it holds no kb.toml. To make one there: {TO_MAKE}", str(caught.exception))

    def test_said_once_and_the_command_runs_as_printed(self) -> None:
        kb = self.here / "a wiki"
        for command, args in ((query, ["x"]), (words, ["--missing"]), (check, [])):
            said = self.refused(command, *args, "--kb", str(kb))
            self.assertLessEqual(said.count(NO_WIKI), 1, said)
        said = self.refused(words, "--missing", "--kb", str(kb))
        self.assertEqual(said.count(NO_WIKI), 1, said)
        self.ok(init, *command_in(said))
        self.assertTrue((kb / "kb.toml").is_file())

    def test_a_name_that_is_on_no_list(self) -> None:
        said = self.refused(words, "--missing", "--kb", "kb2")
        self.assertIn("kb2 is not on your list (empty).", said)
        self.assertIn(f" To make a new one here: {TO_MAKE}--pack <pack> --kb ./kb2", said)
        self.ok(init, *command_in(said))
        self.assertTrue((self.here / "kb2" / "kb.toml").is_file())

    def test_no_command_for_what_is_no_name(self) -> None:
        said = self.refused(words, "--missing", "--kb", "@Kb 2")
        self.assertIn("is not on your list", said)
        self.assertNotIn(TO_MAKE, said)


class TestHowManyLackWords(ElsewhereCase):
    def counted(self, kb: str) -> dict:
        said = self.ok(words, "--kb", kb, "--missing", "--count")
        self.assertEqual(len(said.splitlines()), 1, said)
        return json.loads(said)

    def listed(self, kb: str) -> dict[str, int]:
        rows = json.loads(self.ok(words, "--kb", kb, "--missing"))
        return {kind: sum(row["type"] == kind for row in rows) for kind in sorted({row["type"] for row in rows})}

    def test_as_many_as_the_list_has_by_type(self) -> None:
        from hosted import accept_places
        from test_query_alignment import _shop_kb_copy

        shop, _, _ = _shop_kb_copy(self)
        accept_places(self, shop, ROOT / "examples" / "shop" / "code", ROOT / "examples" / "shop" / "docs")
        codec = SqlDumpCodec()
        rows = codec.read(str(shop / "dumps"))  # the example has words for its rows: start without them
        for table, column in (("term", "concept"), ("node_concept", "concept"), ("concept", "key")):
            rows.set_table(table, [r for r in rows.table(table) if not r[column].startswith("say.")])
        rows.set_table("review", [r for r in rows.table("review") if "|say." not in r["row_key"]])
        codec.write(str(shop / "dumps"), rows)
        before = self.counted(str(shop))
        self.assertEqual(before["without_words"], self.listed(str(shop)))
        one = json.loads(self.ok(words, "--kb", str(shop), "--missing"))[0]
        self.ok(words, "--kb", str(shop), "--row", one["id"], "--add", "zzz qqq")
        after = self.counted(str(shop))
        self.assertEqual(after["of"], before["of"])
        self.assertEqual(after["without_words"].get(one["type"], 0), before["without_words"][one["type"]] - 1)
        self.assertEqual(after["without_words"], self.listed(str(shop)))

    def test_an_empty_wiki(self) -> None:
        self.ok(init, "--pack", "code-repo", "--kb", "kb")
        self.assertEqual(self.counted("kb"), {"without_words": {}, "of": {}})

    def test_the_count_belongs_to_the_missing_ones(self) -> None:
        self.ok(init, "--pack", "code-repo", "--kb", "kb")
        self.assertIn("--count", self.refused(words, "--kb", "kb", "--review", "--count"))


if __name__ == "__main__":
    unittest.main()
