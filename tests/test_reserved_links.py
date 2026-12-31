"""Kinds of links to another KB that a later version may add: this one says so and changes nothing."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
import unittest.mock
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.peers import read_identity
from gungye_wiki.application.pack_service import lint_pack_at
from scripts import (
    add_source, answer, build, cache, check, connect, ddl, delete, design_unit, extract, fetch, group, import_items, ingest, init, link, log, migrate, move_wiki, own_reader, pack, peers, pick, promote, push_check, query,
    read_documents, record, refresh, restore, review, review_window, split, sync, trust, update, words,
)
from scripts import clear_old_text, search_originals
from scripts import eval as evaluate
from scripts import map as map_script
from tests import sourced  # noqa: E402
from tests.living_codec import WikiCodec, of_the_format_before, plant_rows, read_rows
from tests.test_peers import ID, PeersCase, run

ROOT = Path(__file__).resolve().parents[1]
SAYS = "needs a newer version of Gungye Wiki"
NODE = {"summary": "", "attrs_json": "{}", "origin": "agent", "confidence": "heuristic"}
RULE = {**NODE, "id": "rule.a", "type": "policy_rule", "label": "a", "attrs_json": '{"doc_id":"a"}'}
ROWS: dict[str, dict[str, Any]] = {
    "source": {"name": "kb.shop", "kind": "ext.group", "location": "", "main_branch": None, "settings_json": json.dumps({"id": ID})},
    "node": {**NODE, "id": "ext.kb.shop/rule.x", "type": "ext.page", "label": "x"},
    "edge": {"src": "rule.a", "rel": "ext.part_of", "dst": "ext.kb.shop/rule.x", "origin": "agent", "confidence": "heuristic", "attrs_json": "{}"},
    "evidence": {"row_key": "node:rule.a", "seq": 1, "kind": "ext.page_part", "source": "docs", "locator_json": "{}", "anchor_json": "{}"},
}


def planted(kb: Path, *rows: tuple[str, dict[str, Any]]) -> Path:
    """The files of this wiki hold these rows as well, written as its format writes them."""
    dumps = str(kb / "dumps")
    there = read_rows(WikiCodec(), dumps)
    for table, row in rows:
        there.upsert(table, row)
    plant_rows(dumps, there)
    return kb


def files(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file() and p.name not in ("dumps.lock", "dumps.turn")}


class TestReserved(PeersCase):
    def kb_with(self, table: str, *, older: bool = False) -> Path:
        kb = self.new_kb(f"{'older' if older else 'kb'}-{table}")
        if older:
            of_the_format_before(kb)
        return planted(kb, (table, ROWS[table]))

    def commands(self) -> list[tuple]:
        key, docs, unit = "node:rule.a", str(self.tmp / "docs"), ["--source", "docs", "--unit-id", "u-1"]
        row = {"id": "rule.a", "type": "policy_rule", "label": "a", "summary": "", "attrs_json": "{}", "origin": "agent", "confidence": "heuristic"}
        url = "https://www.figma.com/design/abc/x?node-id=1-2"
        return [
            (query, "refund"), (answer, "refund"), (answer, "refund", "--format", "json"), (pick, "--sql", str(self.tmp / "pick.sql"), "refund"), (check,), (check, "--gate", "merge"),
            (build,), (build, "--discard-db-changes"), (fetch,), (update,), (update, "--no-map"), (refresh,), (ingest,), (extract,), (map_script,),
            (map_script, "--gaps"), (sync, "once"), (sync, "plan"), (migrate,), (migrate, "--ids"), (migrate, "--ids", "--apply"),
            (review, "next"), (review, "add", "--row-key", key, "--sha256", "0" * 64, "--verdict", "pass", "--reason", "x"),
            (review_window, "--export-queue"), (promote, key),
            (delete, key, "--reason", "x", "--apply"), (delete, "--purge", key, "--apply"), (restore, key, "--apply"),
            (link, "list"), (link, "add", "rule.a", "shop", "rule.x"), (link, "remove", "rule.a", "shop", "rule.x", "--reason", "x"),
            (add_source, "docs", docs, "--kind", "doc"), (record, "node", "--json", json.dumps(row)), 
            (words, "--missing"), (words, "--review"), (read_documents,), (read_documents, "--next"), (evaluate,), (group,), (group, "--status"), (group, "--clear"), (log, "index"), (log, "ask", "refund"), (log, "report"), (ddl,), (cache, "stats"), (pack, "add", "packs/jira-tickets"), (pack, "remove", "packs/code-repo"), (cache, "purge"),
            (connect, "figma", "status", url, *unit), (connect, "jira", "sync", "https://jira.example.com/browse/TEAM-1", "--source", "docs"),
            (design_unit, "status", *unit), (design_unit, "import-dir", docs, "--source", "docs"), (design_unit, "lint", "--source", "docs"),
            (design_unit, "export-bundle", "--source", "docs", "--out", str(self.tmp / "out")), (trust,),
            (import_items, str(self.tmp / "items.json")), (import_items, str(self.tmp / "items.json"), "--apply"),
            (move_wiki, "--to", str(self.tmp / "moved")), (move_wiki, "--to", str(self.tmp / "moved"), "--apply"),
            (own_reader, "list"), (search_originals, "refund"), (clear_old_text, "--source", "docs"), (clear_old_text, "--source", "docs", "--apply"),
            (split, "--row", "rule.a", "--out", str(self.tmp / "chosen.md")), (split, "--apply", str(self.tmp / "chosen.md"), "--to", str(self.tmp / "part")),
        ]

    def test_every_command_says_it_and_changes_nothing(self) -> None:
        (self.tmp / "docs" / "u-1").mkdir(parents=True)
        (self.tmp / "pick.sql").write_text("SELECT id FROM node", encoding="utf-8")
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
        tried = {Path(command.__file__).name for command, *_ in self.commands()}
        tried |= {"push_check.py", "_move_all.py"}  # tried below: the first stops nothing, the second goes over the list
        tried |= {"_log_apart.py"}  # it opens the main log: test_logs_apart.py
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
            for older in (False, True):
                with self.subTest(table=table, older=older):
                    self.assertIn(SAYS, self.refused(query, "refund", "--kb", str(self.kb_with(table, older=older))))

    def test_the_move_of_all_wikis_leaves_it_alone(self) -> None:
        kb = self.kb_with("source", older=True)
        self.ok(peers, "name", "--name", "shop", "--kb", str(kb))
        self.ok(peers, "add", str(kb))
        for more in ((), ("--apply",)):
            with self.subTest(more=more):
                before = files(kb)
                self.assertIn(SAYS, run(migrate, "--format", "--all", *more)[1])
                self.assertEqual(files(kb), before)

    def test_newer_link_with_detail_file_is_refused_and_untouched(self) -> None:
        from gungye_wiki.domain.sqldump6_names import subtype_slug

        docs = self.tmp / "docs-detail"
        docs.mkdir(parents=True)
        (docs / "doc.md").write_text("# a\n", encoding="utf-8")
        kb = planted(
            self.new_kb("kb-detail"),
            ("node", RULE),
            ("node", {**ROWS["node"], "attrs_json": '{"url":"https://example.com/p"}'}),
            ("edge", {**ROWS["edge"], "attrs_json": '{"weight":1}'}),
        )
        node_detail = kb / "dumps" / f"{subtype_slug('node', 'ext.page')}.sql"
        edge_detail = kb / "dumps" / f"{subtype_slug('edge', 'ext.part_of')}.sql"
        self.assertTrue(node_detail.is_file(), f"missing {node_detail}")
        self.assertTrue(edge_detail.is_file(), f"missing {edge_detail}")
        before = files(kb)
        for command, *args in (
            (query, "refund"),
            (add_source, "docs", str(docs), "--kind", "doc"),
            (pack, "add", "packs/jira-tickets"),
            (delete, "--purge", "node:rule.a", "--apply"),
            (init, "--pack", "packs/code-repo", "--force"),
        ):
            with self.subTest(command=command.__name__, args=args):
                code, out = run(command, *args, "--kb", str(kb))
                self.assertNotEqual(code, 0, out)
                self.assertIn(SAYS, out)
                self.assertEqual(files(kb), before)

    def test_ordinary_rows_that_only_look_like_it_are_read(self) -> None:
        kb = planted(self.new_kb("home"), ("node", {**RULE, "id": "ext.kb.shop/rule.x", "label": "ext.page"}))
        self.assertNotIn(SAYS, self.ok(query, "refund", "--kb", str(kb)))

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
        kb = self.tmp / "home"
        self.ok(init, "--pack", str(folder), "--kb", str(kb))
        planted(kb, ("node", RULE), ("node", {**ROWS["node"], "id": "shop.rule.x", "type": "external"}),
                ("edge", {**ROWS["edge"], "rel": "refers_to", "dst": "shop.rule.x"}))
        self.assertNotIn(SAYS, self.ok(query, "refund", "--kb", str(kb)))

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
        with unittest.mock.patch("gungye_wiki.adapters.vcs.questions._outside", return_value=None):
            for command, *args in self.commands():
                if command is not trust:
                    with self.subTest(command=command.__name__, args=args):
                        self.assertIn("rename it", self.refused(command, *args, "--kb", str(kb)))
                        self.assertEqual(files(self.tmp), before)


if __name__ == "__main__":
    unittest.main()
