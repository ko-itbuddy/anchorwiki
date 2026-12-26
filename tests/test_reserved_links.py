"""Kinds of links to another KB that a later version may add: this one says so and changes nothing."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
import unittest.mock
from pathlib import Path

from kagkit.adapters.pack_toml import TomlPackLoader
from kagkit.adapters.peers import read_identity
from kagkit.application.pack_service import lint_pack_at
from scripts import (
    add_source, answer, build, cache, check, connect, ddl, delete, design_unit, extract, fetch, group, import_items, ingest, init, link, log, migrate, move_wiki, own_reader, pack, peers, promote, push_check, query,
    read_documents, record, refresh, restore, review, split, sync, trust, update, words,
)
from scripts import eval as evaluate
from scripts import map as map_script
from tests.test_peers import ID, PeersCase, run
from tests import sourced  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SAYS = "needs a newer version of AnchorWiki"
SOURCE = f"""INSERT INTO "source" ("name", "kind", "location", "main_branch", "settings_json", "uid") VALUES ('kb.shop', 'ext.group', '', NULL, '{{"id":"{ID}"}}', '0000000000001');\n"""
ROWS = {
    "source": SOURCE,
    "node": """INSERT INTO "node" ("id", "type", "label", "summary", "attrs_json", "origin", "confidence", "uid") VALUES ('ext.kb.shop/rule.x', 'ext.page', 'x', '', '{}', 'extract', 'tool-checked', '0000000000002');\n""",
    "edge": """INSERT INTO "edge" ("src", "rel", "dst", "origin", "confidence", "uid") VALUES ('rule.a', 'ext.part_of', 'ext.kb.shop/rule.x', 'agent', 'heuristic', '0000000000003');\n""",
    "evidence": """INSERT INTO "evidence" ("row_key", "seq", "kind", "source", "locator_json", "anchor_json", "uid") VALUES ('node:rule.a', 1, 'ext.page_part', 'docs', '{}', '{}', '0000000000004');\n""",
}


def files(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file() and p.name not in ("dumps.lock", "dumps.turn")}


class TestReserved(PeersCase):
    def kb_with(self, *tables: str) -> Path:
        kb = self.new_kb("kb-" + "-".join(tables))
        for table in tables:
            (kb / "dumps" / f"{table}.sql").write_bytes(ROWS[table].encode("utf-8"))
        return kb

    def commands(self) -> list[tuple]:
        key, docs, unit = "node:rule.a", str(self.tmp / "docs"), ["--source", "docs", "--unit-id", "u-1"]
        row = {"id": "rule.a", "type": "policy_rule", "label": "a", "summary": "", "attrs_json": "{}", "origin": "agent", "confidence": "heuristic"}
        url = "https://www.figma.com/design/abc/x?node-id=1-2"
        return [
            (query, "refund"), (answer, "refund"), (answer, "refund", "--format", "json"), (check,), (check, "--gate", "merge"),
            (build,), (build, "--discard-db-changes"), (fetch,), (update,), (update, "--no-map"), (refresh,), (ingest,), (extract,), (map_script,),
            (map_script, "--gaps"), (sync, "once"), (sync, "plan"), (migrate,), (migrate, "--ids"), (migrate, "--ids", "--apply"),
            (review, "next"), (review, "add", "--row-key", key, "--sha256", "0" * 64, "--verdict", "pass", "--reason", "x"), (promote, key),
            (delete, key, "--reason", "x", "--apply"), (delete, "--purge", key, "--apply"), (restore, key, "--apply"),
            (link, "list"), (link, "add", "rule.a", "shop", "rule.x"), (link, "remove", "rule.a", "shop", "rule.x", "--reason", "x"),
            (add_source, "docs", docs, "--kind", "doc"), (record, "node", "--json", json.dumps(row)), 
            (words, "--missing"), (words, "--review"), (read_documents,), (read_documents, "--next"), (evaluate,), (group,), (group, "--status"), (group, "--clear"), (log, "index"), (log, "ask", "refund"), (log, "report"), (ddl,), (cache, "stats"), (pack, "add", "packs/jira-tickets"), (pack, "remove", "packs/code-repo"), (cache, "purge"),
            (connect, "figma", "status", url, *unit), (connect, "jira", "sync", "https://jira.example.com/browse/TEAM-1", "--source", "docs"),
            (design_unit, "status", *unit), (design_unit, "import-dir", docs, "--source", "docs"), (design_unit, "lint", "--source", "docs"),
            (design_unit, "export-bundle", "--source", "docs", "--out", str(self.tmp / "out")), (trust,),
            (import_items, str(self.tmp / "items.json")), (import_items, str(self.tmp / "items.json"), "--apply"),
            (move_wiki, "--to", str(self.tmp / "moved")), (move_wiki, "--to", str(self.tmp / "moved"), "--apply"),
            (own_reader, "list"),
            (split, "--row", "rule.a", "--out", str(self.tmp / "chosen.md")), (split, "--apply", str(self.tmp / "chosen.md"), "--to", str(self.tmp / "part")),
        ]

    def test_every_command_says_it_and_changes_nothing(self) -> None:
        (self.tmp / "docs" / "u-1").mkdir(parents=True)
        (self.tmp / "docs" / "u-1" / "doc.md").write_text("# a\n", encoding="utf-8")
        (self.tmp / "items.json").write_text('{"format": 1, "tool": "old", "items": []}', encoding="utf-8")
        for table in ("source", "evidence"):
            kb = self.kb_with(table)
            before = files(self.tmp)
            for command, *args in self.commands():
                if command is trust and table != "source":
                    continue  # it reads only where the sources lie
                with self.subTest(command=command.__name__, args=args, table=table):
                    code, out = run(command, *args, "--kb", str(kb))
                    self.assertNotEqual(code, 0, out)
                    self.assertIn(SAYS, out)
                    self.assertEqual(out.count(SAYS), 1, out)
                    self.assertEqual(files(self.tmp), before)

    def test_no_command_is_missing_above(self) -> None:
        """A new command that opens a KB has to be tried as well."""
        tried = {Path(command.__file__).name for command, *_ in self.commands()} | {"push_check.py"}  # it stops nothing: tried below
        opening = {p.name for p in (ROOT / "scripts").glob("*.py") if p.name != "_wiring.py" and "load_kb_context(" in p.read_text(encoding="utf-8")}
        self.assertEqual(opening - tried, set())

    def test_the_push_check_says_it_and_goes_on(self) -> None:
        kb = self.kb_with("source")
        subprocess.run(["git", "init", "-q"], cwd=kb, check=True)
        before = files(kb)
        code, out = run(push_check, "--status", "--kb", str(kb))
        self.assertEqual(code, 0, out)
        self.assertIn(SAYS, out)
        self.assertEqual(files(kb), before)

    def test_starting_over_leaves_it_alone(self) -> None:
        kb = self.kb_with("source")
        before = files(kb)
        self.assertIn(SAYS, self.refused(init, "--pack", "packs/code-repo", "--kb", str(kb), "--force"))
        self.assertEqual(files(kb), before)

    def test_each_kind_of_row_is_enough(self) -> None:
        for table in ROWS:
            with self.subTest(table=table):
                self.assertIn(SAYS, self.refused(query, "refund", "--kb", str(self.kb_with(table))))

    def test_ordinary_rows_that_only_look_like_it_are_read(self) -> None:
        kb = self.new_kb("home")
        (kb / "dumps" / "node.sql").write_bytes(ROWS["node"].replace("ext.page", "external").replace("'x', ''", "'ext.page', ''").encode("utf-8"))
        self.assertNotIn(SAYS, run(query, "refund", "--kb", str(kb))[1])

    def test_a_listed_kb_with_links_does_not_stop_the_others(self) -> None:
        """Its texts are still compared with what is written here."""
        shop, home = self.kb_with("source"), self.new_kb("home")
        self.ok(peers, "name", "--name", "shop", "--kb", str(shop))
        self.ok(peers, "add", str(shop))
        row = {"id": "rule.a", "type": "policy_rule", "label": "a", "summary": f"see {read_identity(shop).id}", "attrs_json": '{"doc_id":"a"}', "origin": "agent", "confidence": "heuristic"}
        self.assertIn("of the knowledge base shop", self.refused(record, "node", "--json", json.dumps(row), *sourced.a_line(home), "--kb", str(home)))
        self.ok(record, "node", "--json", json.dumps({**row, "summary": "mine"}), *sourced.a_line(home), "--kb", str(home))

    def test_a_pack_may_not_take_the_names(self) -> None:
        for file, old, new, said in (
            ("types.toml", "[types.policy_rule", "[types.\"ext.item\"", "node type 'ext.item'"),
            ("types.toml", "[rels.implements", "[rels.\"ext.same_as\"", "relation 'ext.same_as'"),
            ("evidence.toml", "[kinds.doc", "[kinds.\"ext.kb_item\"", "evidence kind 'ext.kb_item'"),
        ):
            with self.subTest(said=said):
                folder = self.tmp / re.sub(r"\W+", "-", said)
                shutil.copytree(ROOT / "packs" / "code-repo", folder)
                text = (folder / file).read_text(encoding="utf-8")
                self.assertIn(old, text)
                (folder / file).write_text(text.replace(old, new, 1), encoding="utf-8")
                errors = [e for e in lint_pack_at(TomlPackLoader(), str(folder))[1] if said in e and "rename" in e]
                self.assertEqual(len(errors), 1)
                self.assertIn(errors[0], self.refused(pack, "lint", str(folder)))

    def test_a_pack_may_have_the_ordinary_words(self) -> None:
        """`external`, `same_as` and `refers_to` are words that people choose."""
        folder = self.tmp / "mine"
        shutil.copytree(ROOT / "packs" / "code-repo", folder)
        with (folder / "types.toml").open("a", encoding="utf-8") as out:
            out.write('\n[types.external]\nlabel_ko = "x"\nwriter = "tool"\n')
            for name in ("same_as", "refers_to"):
                out.write(f'\n[rels.{name}]\nlabel_ko = "x"\nsrc = ["policy_rule"]\ndst = ["external"]\nwriter = "tool"\n')
        self.ok(pack, "lint", str(folder))
        kb = self.new_kb("home")
        for table in ("node", "edge"):
            said = ROWS[table].replace("ext.page", "external").replace("ext.part_of", "refers_to").replace("ext.kb.shop/", "shop.")
            (kb / "dumps" / f"{table}.sql").write_bytes(said.encode("utf-8"))
        self.assertNotIn(SAYS, run(query, "refund", "--kb", str(kb))[1])

    def test_no_command_goes_on_with_such_a_pack(self) -> None:
        folder = self.tmp / "mine"
        shutil.copytree(ROOT / "packs" / "code-repo", folder)
        (self.tmp / "docs" / "u-1").mkdir(parents=True)
        (self.tmp / "docs" / "u-1" / "doc.md").write_text("# a\n", encoding="utf-8")
        (self.tmp / "items.json").write_text('{"format": 1, "tool": "old", "items": []}', encoding="utf-8")
        kb = self.new_kb("home")
        with (folder / "types.toml").open("a", encoding="utf-8") as out:
            out.write('\n[types."ext.item"]\nlabel_ko = "x"\nwriter = "tool"\n')
        self.assertIn("rename it", self.refused(init, "--pack", str(folder), "--kb", str(self.tmp / "new")))
        self.assertFalse((self.tmp / "new").exists())
        text = (kb / "kb.toml").read_text(encoding="utf-8")
        (kb / "kb.toml").write_text(re.sub(r'pack = "[^"]*"', f'pack = "{folder.as_posix()}"', text), encoding="utf-8")
        before = files(self.tmp)
        with unittest.mock.patch("kagkit.adapters.vcs.questions._outside", return_value=None):
            for command, *args in self.commands():
                if command is not trust:
                    with self.subTest(command=command.__name__, args=args):
                        self.assertIn("rename it", self.refused(command, *args, "--kb", str(kb)))
                        self.assertEqual(files(self.tmp), before)


if __name__ == "__main__":
    unittest.main()
