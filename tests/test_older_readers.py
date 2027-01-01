"""A shared wiki is not given what an older reader refuses, until the caller says that every reader is updated."""

from __future__ import annotations

import io
import os
import sys
import tempfile
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.domain import older_readers  # noqa: E402
from scripts import add_source, init, pack, update  # noqa: E402
from scripts import map as map_cli  # noqa: E402
from tests.living_codec import rows_here  # noqa: E402
from test_map_kb import git, run  # noqa: E402
from test_map_write import commit  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402

TABLE = "CREATE TABLE shop.orders (id INT PRIMARY KEY);\n"
WIDER = "CREATE TABLE shop.orders (id INT PRIMARY KEY, total INT);\n"
PROCEDURE = "CREATE PROCEDURE shop.{name}() BEGIN SELECT * FROM shop.orders; END;\n"
TYPES_OF_0_9_5 = {  # pack -> (types, kinds of evidence) that an older reader knows
    "code-repo": ("binding class cluster column database decision field function gap grouping module option policy_rule queue route "
                  "schedule schema source_index table", "code doc minutes note"),
    "confluence-wiki": ("page section spec_rule", "design doc"),
    "github-projects": ("gh_discussion gh_issue gh_milestone gh_project gh_pull", "design doc"),
    "jira-tickets": ("decision option requirement ticket", "design doc minutes note"),
    "policy-docs": ("article obligation penalty regulation", "doc law"),
    "ui-design": ("component flow screen spec_rule", "design doc"),
    "work-log": ("decision done lesson option project todo waiting", "lessons log"),
}


class TestWhatAnOlderReaderDoesNotKnow(unittest.TestCase):
    def test_every_type_and_kind_that_came_later_is_named(self) -> None:
        for pack, (types, kinds) in TYPES_OF_0_9_5.items():
            with self.subTest(pack):
                here = ROOT / "packs" / pack
                now = tomllib.loads((here / "types.toml").read_text(encoding="utf-8"))["types"]
                cited = tomllib.loads((here / "evidence.toml").read_text(encoding="utf-8"))["kinds"]
                self.assertEqual(set(now) - set(types.split()), set(older_readers.NEWER_NODE_TYPES.get(pack, ())))
                self.assertEqual(set(cited) - set(kinds.split()), set(older_readers.NEWER_SOURCE_KINDS.get(pack, ())))


def rows_of(**tables: list[dict[str, str]]) -> SimpleNamespace:
    return SimpleNamespace(table=lambda name: tables.get(name, []))


class TestRowsAnOlderReaderRefuses(unittest.TestCase):
    def test_every_pack_that_came_later_is_named(self) -> None:
        here = {config.parent.name for config in (ROOT / "packs").glob("*/pack.toml")}
        self.assertEqual(here - set(TYPES_OF_0_9_5), older_readers.NEWER_PACKS)

    def test_new_types_kinds_and_the_relations_between_old_types(self) -> None:
        newer = older_readers.Newer.of(["code-repo"])
        nodes = [{"id": "f", "type": "function"}, {"id": "c", "type": "class"}, {"id": "r", "type": "route"}]
        edges = [{"src": "f", "rel": "requests", "dst": "r"}, {"src": "c", "rel": "has", "dst": "f"}]
        self.assertEqual(newer.found_in(rows_of(node=nodes, edge=edges, source=[{"kind": "code"}])), [])
        added = [{"src": "c", "rel": "requests", "dst": "r"}, {"src": "f", "rel": "guards", "dst": "r"}]
        rows = rows_of(node=[*nodes, {"id": "t", "type": "trigger"}], edge=[*edges, *added], source=[{"kind": "media"}])
        self.assertEqual(newer.found_in(rows), ["guards", "media", "requests", "trigger"])
        self.assertEqual(older_readers.Newer.of([]).found_in(rows), [])  # a pack of the wiki's own is read with its own types


@NEEDS_PARSERS
class TestASharedWiki(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "wiki"
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(self.root.parent / "cache")))
        self.kb = self.root / "kb"
        self.root.mkdir()
        git(self.root, "init", "-b", "main")
        commit(self.root, {"db/schema.sql": TABLE})
        self.done(init.main, "--pack", "code-repo", "--name", "shop")
        self.done(add_source.main, "db", "../db", "--kind", "code", "--settings", '{"ddl": {"schema": "shop", "dialect": "mysql"}}')
        self.done(update.main)

    def done(self, main, *args: str) -> str:
        code, out, err = run(main, *args, "--kb", str(self.kb))
        self.assertEqual(code, 0, (out, err))
        return out

    def share(self) -> None:
        git(self.root, "remote", "add", "team", "https://example.invalid/wiki.git")

    def stored(self) -> dict[str, bytes]:
        return {path.relative_to(self.kb).as_posix(): path.read_bytes() for path in sorted((self.kb / "dumps").rglob("*.sql"))}

    def procedures(self) -> set[str]:
        return {node["label"].rpartition(".")[2] for node in rows_here(self.kb).table("node") if node["type"] == "procedure"}

    def test_update_stops_and_leaves_every_file_until_the_readers_are_said_to_be_updated(self) -> None:
        self.share()
        before = self.stored()
        commit(self.root, {"db/schema.sql": WIDER + PROCEDURE.format(name="total")})  # the new column alone would be stored
        code, out, err = run(update.main, "--kb", str(self.kb))
        self.assertEqual(code, 1, (out, err))
        for told in ("'procedure'", "0.10.0", "--readers-updated", "as it was before this update"):
            self.assertIn(told, err)
        self.assertEqual(self.stored(), before)
        self.done(update.main, "--readers-updated")
        self.assertEqual(self.procedures(), {"total"})
        commit(self.root, {"db/schema.sql": WIDER + PROCEDURE.format(name="total") + PROCEDURE.format(name="count")})
        self.done(update.main)  # no older reader is left: nothing to say again
        self.assertEqual(self.procedures(), {"total", "count"})

    def test_a_single_command_stops_too(self) -> None:
        self.share()
        commit(self.root, {"db/schema.sql": TABLE + PROCEDURE.format(name="total")})
        with self.assertRaises(older_readers.OlderReadersWouldBreak) as stopped, redirect_stdout(io.StringIO()):
            map_cli.main(["--kb", str(self.kb)])
        self.assertIn("--readers-updated", str(stopped.exception.code))  # a text, so the program ends with it and code 1
        self.assertEqual(self.procedures(), set())

    def test_a_new_pack_is_not_added_until_the_readers_are_said_to_be_updated(self) -> None:
        self.share()
        config = (self.kb / "kb.toml").read_bytes()
        with self.assertRaises(older_readers.OlderReadersWouldBreak) as stopped, redirect_stdout(io.StringIO()):
            pack.main(["add", "packs/marketing", "--kb", str(self.kb)])
        self.assertIn("'marketing'", str(stopped.exception.code))
        self.assertEqual((self.kb / "kb.toml").read_bytes(), config)
        self.done(pack.main, "add", "packs/marketing", "--readers-updated")
        commit(self.root, {"db/schema.sql": TABLE + PROCEDURE.format(name="total")})
        self.done(update.main)  # no older reader is left for this wiki

    def test_a_source_of_a_new_kind_is_asked_about_once(self) -> None:
        self.share()
        commit(self.root, {"shots/note.md": "# Shots\n", "more/app.py": "def total(items):\n    return sum(items)\n"})
        self.done(add_source.main, "shots", "../shots", "--kind", "media", "--readers-updated")
        self.done(add_source.main, "more", "../more", "--kind", "code")

    def test_what_an_older_reader_can_read_is_stored_as_ever(self) -> None:
        self.share()
        before = self.stored()
        commit(self.root, {"db/schema.sql": WIDER})
        self.done(update.main)
        self.assertNotEqual(self.stored(), before)

    def test_a_wiki_without_a_remote_is_not_stopped(self) -> None:
        commit(self.root, {"db/schema.sql": TABLE + PROCEDURE.format(name="total")})
        self.done(update.main)
        self.assertEqual(self.procedures(), {"total"})


if __name__ == "__main__":
    unittest.main()
