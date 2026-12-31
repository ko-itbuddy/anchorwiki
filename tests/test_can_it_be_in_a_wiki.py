"""Can this column be empty: over a wiki that the commands filled from a repository, by lookups alone."""

from __future__ import annotations

import json
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.adapters.cache.passing_folder import passing_folder
from gungye_wiki.application.can_it_be_uc import SqlReading, can_column_be
from gungye_wiki.application.view_uc import CheckedView, open_view
from gungye_wiki.domain.can_it_be import (
    CAN, NO_WAY_FOUND, DEFINITION_READ, NO_OPEN_PLACE, NOT_NAMED, SOURCES_READ, UNKNOWN, WRITERS_KNOWN, Verdict, Writer,
)
from gungye_wiki.domain.value_use import ROW_LEFT_OUT
from scripts import _wiring, add_source, ddl, init
from test_map_kb import run
from test_map_write import commit, git
from test_table_access import needs_parsers
from tests import test_ddl_kb
from tests.test_lookups_use_an_index import ROOT, Watch

SCHEMA = """CREATE TABLE orders (id BIGINT NOT NULL AUTO_INCREMENT, receiver_name VARCHAR(40), PRIMARY KEY (id)) ENGINE=InnoDB;
CREATE TABLE score (
  order_id BIGINT NOT NULL,
  receiver_name VARCHAR(40)
) ENGINE=InnoDB;
"""
SERVICE = """package shop;
class ScoreJob {
  private final org.springframework.jdbc.core.JdbcTemplate jdbc;
  void fill() { jdbc.update("INSERT INTO score (order_id, receiver_name) SELECT id, receiver_name FROM orders WHERE receiver_name IS NOT NULL"); }
%s}
"""
COLUMN = "column.shop/main/score::receiver_name"


@needs_parsers
class InAWikiTest(unittest.TestCase):
    ddl, rows, gaps, bind, record, verdict = (getattr(test_ddl_kb.TestTablesInKb, name) for name in ("ddl", "rows", "gaps", "bind", "record", "verdict"))

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb, self.shop = self.root / "kb", self.root / "shop"
        self.assertEqual(run(init.main, "--kb", str(self.kb), "--pack", str(ROOT / "packs" / "code-repo"))[0], 0)
        self.shop.mkdir()
        git(self.shop, "init", "-b", "main")
        commit(self.shop, {"src/ScoreJob.java": SERVICE % "", "db/V1__start.sql": SCHEMA})
        done = run(add_source.main, "shop", "../shop", "--kb", str(self.kb), "--kind", "code", "--branch", "main",
                   "--settings", json.dumps({"ddl": {"schema": "main", "dialect": "mysql"}}))
        self.assertEqual(done[0], 0, done)
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as config:
            config.write('\n[fallback_ok]\nshop = "test"\n')
        self.ddl()
        self.bind(server="shop", client="shop")
        self.verdict("node:bind.shop/db%3Adefault", "pass")
        self.ddl()

    def ask(self, word: str = ROW_LEFT_OUT) -> tuple[Verdict, dict[tuple[str, str], str]]:
        """As a command would: a checked view, the readers of ddl.py, and one word for every INSERT."""
        from gungye_wiki.adapters.route_map.commit_tree import CommitSourceTree
        from gungye_wiki.adapters.table_access.texts_in_code import texts_in

        ctx = _wiring.load_kb_context(str(self.kb))
        vcs = _wiring.make_vcs_by_kind()
        code = vcs["code"]

        def said(view: CheckedView, column: str, functions: Sequence[str]) -> list[Writer]:
            self.asked = list(functions)
            return [Writer(id=one, rel="creates", if_empty=word, where="shop:src/ScoreJob.java:4", tool=True) for one in functions]

        with passing_folder("kag-view-") as folder:
            stores, cache, notes = _wiring.make_view(ctx.cfg, ctx.kb_dir, folder)
            view, errors = open_view(ctx.fs, ctx.codec, ctx.clock, ctx.pack, vcs, _wiring.make_evidence_adapters(ctx.kb_dir), kb_dir=str(ctx.kb_dir),
                                     dump_dir=str(ctx.dump_dir), stores=stores, notes=notes, cache=cache, latest_sources=ctx.snapshotted,
                                     history=_wiring.make_history(), peers=ctx.peers)
            assert view is not None, errors
            with ctx.codec.look(str(ctx.dump_dir), "source") as unit:
                sources = unit.find("source")
            watch = Watch()
            with watch.on():
                found = can_column_be(view, ctx.pack, COLUMN, sources, code, ctx.fs, str(ctx.kb_dir), decided=said,
                                      sql=SqlReading(lambda pinned: CommitSourceTree(code, pinned), lambda: ddl._make_readers()[0], texts_in))
        assert found is not None
        self.assertGreater(watch.statements, 0)
        return found, watch.found

    def first(self) -> str:
        found, _ = self.ask()
        self.assertEqual(found.said, UNKNOWN)
        assert found.first_missing is not None
        return found.first_missing.condition

    def test_every_verdict_and_no_table_read_whole(self) -> None:
        found, whole = self.ask()
        self.assertEqual((found.said, found.missing), (NO_WAY_FOUND, ()))
        self.assertEqual([line.where for line in found.lines], ["shop:src/ScoreJob.java:4"])
        self.assertEqual([one.rpartition("::")[2] for one in self.asked], ["ScoreJob.fill()"])
        self.assertEqual(whole, {})
        self.assertEqual(self.ask(NOT_NAMED)[0].said, CAN)
        with self.subTest("the repository went on"):
            commit(self.shop, {"db/V2__trigger.sql": "CREATE TRIGGER t BEFORE INSERT ON score FOR EACH ROW SET NEW.receiver_name = NULL;\n"})
            self.assertEqual(self.first(), SOURCES_READ)
            self.ddl()
            self.assertEqual(self.first(), DEFINITION_READ)

    def test_a_second_writer_whose_table_is_known_only_when_it_runs(self) -> None:
        more = '  void any(String table) { jdbc.update("INSERT INTO " + table + " (receiver_name) VALUES (NULL)"); }\n'
        commit(self.shop, {"src/ScoreJob.java": SERVICE % more})
        self.ddl()
        found, _ = self.ask()
        self.assertEqual(found.said, UNKNOWN)
        self.assertIn(NO_OPEN_PLACE, [one.condition for one in found.missing])

    def test_a_second_writer_that_is_known_and_not_decided(self) -> None:
        more = '  void fix() { jdbc.update("UPDATE score SET receiver_name = NULL"); }\n'
        commit(self.shop, {"src/ScoreJob.java": SERVICE % more})
        self.ddl()
        self.assertEqual(self.first(), WRITERS_KNOWN)


if __name__ == "__main__":
    unittest.main()
