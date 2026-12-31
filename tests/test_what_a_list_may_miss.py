"""A list of who uses a table says where it may be short: at places that were left open, and at code that is not read."""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from tests.living_codec import WikiCodec
from gungye_wiki.adapters.table_access.java import JavaTableReader
from gungye_wiki.domain.code_files import without_reader
from gungye_wiki.domain.table_access import direction
from scripts import add_source, answer, build, ddl, fetch, init, map as draw, query, record, update
from tests.sourced import of_gap
from tests.test_ddl_kb import DDL, commit, git
from tests.test_peers import run

ROOT = Path(__file__).resolve().parents[1]
ORDERS = """package shop;
class Orders {
  private final org.springframework.jdbc.core.JdbcTemplate jdbc;
  void add(Long id) { jdbc.update("INSERT INTO orders (id) VALUES (?)", id); }
}
"""
CLEANUP = """package shop;
class CleanupJob {
  private final org.springframework.jdbc.core.JdbcTemplate jdbc;
  void clean(String table) {
    jdbc.update("DELETE FROM " + table);
  }
}
"""
SHOP = """package shop;
import jakarta.persistence.*;
@Entity @Table(name = "orders") class Order { @Id Long id; }
class Shop {
  private final org.springframework.jdbc.core.JdbcTemplate jdbc;
  private final EntityManager em;
  void put(Long id) { jdbc.update("INSERT INTO orders (id) VALUES (?)", id); }
  void fix(Long id) { jdbc.update("UPDATE orders SET total = 0 WHERE id = ?", id); }
  void hide(Long id) { jdbc.update("UPDATE orders SET deleted_at = now() WHERE id = ?", id); }
  void back(Long id) { jdbc.update("UPDATE orders SET deleted_at = NULL WHERE id = ?", id); }
  void turn(Object at) { jdbc.update("UPDATE orders SET deleted_at = ?", at); }
  void drop(Long id) { jdbc.update("DELETE FROM orders WHERE id = ?", id); }
  void both(Long id) {
    jdbc.update("UPDATE orders SET total = 1 WHERE id = ?", id);
    jdbc.update("UPDATE orders SET deleted_at = now() WHERE id = ?", id);
  }
  void keep(Order one) { em.merge(one); }
  Object see() { return jdbc.queryForList("SELECT * FROM orders"); }
}
"""
NIGHTLY = 'package shop\nclass Nightly(val jdbc: JdbcTemplate) { fun run() { jdbc.update("DELETE FROM orders") } }\n'
QUESTION = "orders 테이블에 누가 써?"


class WhatAListMayMissTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(self.top / "c"), GUNGYE_WIKI_CACHE_DIR=str(self.top / "k")))
        self.kb = self.top / "kb"
        self.assertEqual(self.run_it(init, "--pack", str(ROOT / "packs/code-repo"))[0], 0)
        self.add("db", {"V1__start.sql": DDL}, {"ddl": {"schema": "shop"}})
        self.add("api", {"src/Orders.java": ORDERS}, {})
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as config:
            config.write('\n[fallback_ok]\napi = "test"\n')

    def add(self, name: str, files: dict[str, str], settings: dict) -> None:
        (self.top / name).mkdir()
        git(self.top / name, "init", "-b", "main")
        commit(self.top / name, files)
        done = self.run_it(add_source, name, str(self.top / name), "--kind", "code", "--branch", "main", "--settings", json.dumps(settings))
        self.assertEqual(done[0], 0, done[1])

    def run_it(self, command, *args: str) -> tuple[int, str]:
        done = run(command, *args, "--kb", str(self.kb))
        return done[0], "".join(map(str, done[1:]))

    def tables(self) -> None:
        for command in (fetch, ddl, build):
            code, out = self.run_it(command)
            self.assertEqual(code, 0, out)

    def bind(self) -> None:
        """Says that the connection of the code is the database of the definitions."""
        nodes = WikiCodec().read(str(self.kb / "dumps")).table("node")
        gap = next(str(n["id"]) for n in nodes if n["type"] == "gap" and json.loads(n["attrs_json"]).get("base") == "db:default")
        row = {"id": "bind.api/db%3Adefault", "type": "binding", "label": "db:default", "summary": "", "origin": "agent", "confidence": "heuristic",
               "attrs_json": json.dumps({"client": "api", "base": "db:default", "server": "db"})}
        code, out = self.run_it(record, "node", "--json", json.dumps(row), "--gap", gap, *of_gap(self.kb, gap))
        self.assertEqual(code, 0, out)
        self.tables()

    def status(self) -> str:
        return self.run_it(draw, "--status")[1]

    def test_code_in_another_language_is_named_and_nothing_is_called_full(self) -> None:
        self.assertNotIn("not read", self.status())
        commit(self.top / "api", {"src/Nightly.kt": NIGHTLY, "src/test/NightlyTest.kt": NIGHTLY, "build.gradle.kts": "plugins {}\n"})
        out = self.run_it(update)[1]
        self.assertIn("files_in_other_languages=1", self.run_it(draw, "--full", "--dry-run")[1], out)
        status = self.status()
        self.assertIn("code files in a language that is not read: 1 (Kotlin 1): src/Nightly.kt", status)
        line = next(x for x in status.splitlines() if x.startswith("api:"))
        self.assertNotIn("=full", line)

    def test_the_answer_says_what_it_may_miss(self) -> None:
        commit(self.top / "api", {"src/CleanupJob.java": CLEANUP, "src/Nightly.kt": NIGHTLY})
        self.tables()
        self.bind()
        for command, open_said, unread_said in (
            (answer, "정하지 못한 곳이", "읽지 못하는 언어의 코드 파일이 1개 있습니다(Kotlin 1)"),
            (query, "could not be decided, there may be more", "1 code file(s) in a language that is not read (Kotlin 1)"),
        ):
            with self.subTest(command.__name__):
                out = self.run_it(command, QUESTION)[1]
                self.assertRegex(out, f"{re.escape(open_said)}.*src/CleanupJob\\.java:\\d+")
                self.assertRegex(out, f"{re.escape(unread_said)}.*src/Nightly\\.kt")

    def test_a_place_that_may_read_or_write_counts_for_both_questions(self) -> None:
        job = CLEANUP.replace('jdbc.update("DELETE FROM " + table)', "jdbc.execute(Texts.JOB)")
        commit(self.top / "api", {"src/CleanupJob.java": job, "src/Lister.java": ORDERS.replace("Orders", "Lister").replace(
            'update("INSERT INTO orders (id) VALUES (?)", id)', 'queryForList("SELECT * FROM orders")')})
        self.tables()
        self.bind()
        for question in (QUESTION, "orders 테이블을 누가 읽어?"):
            with self.subTest(question):
                self.assertRegex(self.run_it(answer, question)[1], r"정하지 못한 곳이 1곳.*src/CleanupJob\.java:\d+")

        def gaps() -> dict[str, dict]:
            nodes = WikiCodec().read(str(self.kb / "dumps")).table("node")
            return {str(n["id"]): a for n in nodes if n["type"] == "gap" and (a := json.loads(n["attrs_json"])).get("reason") == "table-dynamic"}

        (gap_id, gap), = gaps().items()
        self.assertEqual(gap["rel"], "reads or writes")
        row = {"src": gap["from"], "rel": "writes", "dst": "table.db/shop/orders", "origin": "agent", "confidence": "heuristic"}
        code, out = self.run_it(record, "edge", "--json", json.dumps({**row, "rel": "calls"}), "--gap", gap_id)
        self.assertNotEqual(code, 0, out)
        code, out = self.run_it(record, "edge", "--json", json.dumps(row), "--gap", gap_id)
        self.assertEqual(code, 0, out)
        # The same call, once its text is found: the answer that was given by hand is right about the table, not about the direction.
        commit(self.top / "api", {"src/Texts.java": 'package shop;\nclass Texts { static final String JOB = "SELECT * FROM orders"; }\n'})
        self.tables()
        self.assertEqual(gaps()[gap_id]["state"], "contradicted")

    def test_only_the_question_that_the_missing_table_belongs_to_names_the_place(self) -> None:
        copy = CLEANUP.replace("CleanupJob", "CopyJob").replace('"DELETE FROM " + table', '"INSERT INTO orders SELECT * FROM " + table')
        lister = ORDERS.replace("Orders", "Lister").replace('update("INSERT INTO orders (id) VALUES (?)", id)', 'queryForList("SELECT * FROM orders")')
        commit(self.top / "api", {"src/CopyJob.java": copy, "src/Lister.java": lister})
        self.tables()
        self.bind()
        self.assertRegex(self.run_it(answer, "orders 테이블을 누가 읽어?")[1], r"정하지 못한 곳이 1곳.*src/CopyJob\.java:\d+")
        written = self.run_it(answer, QUESTION)[1]
        self.assertIn("CopyJob.clean", written)
        self.assertIn("2개 중 2개", written)
        packet = json.loads(self.run_it(answer, QUESTION, "--format", "json")[1])
        requested = [g for one in packet["relations"] for g in one["groups"] if g["asked"]]
        self.assertTrue(requested)
        self.assertFalse([g for g in requested if g.get("open")], requested)
        for group in requested:
            for section in self.markdown_groups(written, group["rel"]):
                self.assertNotIn("더 있을 수 있습니다", section)

    def markdown_groups(self, text: str, relation: str) -> list[str]:
        sections: list[list[str]] = []
        for line in text.splitlines():
            if line.startswith("  - **") and f"(`{relation}`):" in line:
                sections.append([line])
            elif sections and line.startswith("    - ") and sections[-1]:
                sections[-1].append(line)
            elif sections and sections[-1]:
                sections.append([])
        self.assertTrue(any(sections), text)
        return ["\n".join(section) for section in sections if section]

    def test_who_writes_names_the_same_places_as_with_the_old_relations(self) -> None:
        """The same code, once stored as `writes` only and once with the kind of change."""
        code = ORDERS.replace("}\n}\n", '}\n  void drop() { jdbc.update("DELETE FROM orders"); }\n  Object see() { return jdbc.queryForList("SELECT * FROM orders"); }\n}\n')
        self.assertIn("void drop", code)
        commit(self.top / "api", {"src/Orders.java": code})

        def places() -> dict[str, set[str]]:
            code, written = self.run_it(answer, QUESTION)
            self.assertEqual(code, 0, written)
            packet = json.loads(self.run_it(answer, QUESTION, "--format", "json")[1])
            by_relation = {
                group["rel"]: {item["id"].split("::Orders.", 1)[1].partition("(")[0] for item in group["items"]}
                for one in packet["relations"] for group in one["groups"] if group["asked"] and group["items"]
            }
            for relation, methods in by_relation.items():
                section = "\n".join(self.markdown_groups(written, relation))
                self.assertNotIn("더 있을 수 있습니다", section)
                for method in methods:
                    self.assertRegex(section, rf"Orders\.{method}\b[^\n]+src/Orders\.java:\d+")
            return by_relation

        read = JavaTableReader.read

        def coarse(reader, *args, **more):
            use = read(reader, *args, **more)
            use.accesses = [replace(a, rel=direction(a.rel), said="", why="") for a in use.accesses]
            return use

        with mock.patch.object(JavaTableReader, "read", coarse):
            self.tables()
            self.bind()
            self.assertEqual(places(), {"writes": {"add", "drop"}})
        self.assertEqual(self.run_it(ddl, "--full")[0], 0)
        self.tables()
        self.assertEqual(places(), {"creates": {"add"}, "deletes": {"drop"}})

    def lists(self, question: str) -> dict[str, set[str]]:
        """What the answer lists for the kind asked for: relation, and what is apart -> the names of the functions or tables."""
        packet = json.loads(self.run_it(answer, question, "--format", "json")[1])
        return {g["rel"] + (f", {g['apart']}" if g.get("apart") else ""): {re.split(r"::Shop\.|/", i["id"])[-1].partition("(")[0] for i in g["items"]}
                for one in packet["relations"] for g in one["groups"] if g["asked"] and g["items"]}

    def test_who_creates_changes_deletes_and_restores(self) -> None:
        commit(self.top / "api", {"src/Orders.java": SHOP})
        self.tables()
        self.bind()
        deletes, marks, back = {"deletes": {"drop"}}, {"updates, marks as deleted": {"hide", "both"}}, {"updates, restores": {"back"}}
        unknown, value = {"writes": {"keep"}}, {"updates, value not in the code": {"turn"}}
        creates, updates = {"creates": {"put"}}, {"updates": {"fix", "both"}}
        for questions, wanted in (
            (("orders 테이블을 누가 지워?", "orders 테이블에서 행을 삭제하는 곳", "who deletes from the orders table?"), deletes | marks | unknown | value),
            (("orders 테이블에 누가 넣어?", "who creates rows in the orders table?"), creates | unknown),
            (("orders 테이블을 누가 고쳐?", "who changes the orders table?"), updates | marks | back | unknown | value),
            (("orders 테이블을 누가 되살려?", "who restores rows of the orders table?"), back | unknown | value),
            (("orders 테이블에 누가 써?", "who writes the orders table?"), creates | updates | deletes | marks | back | unknown | value),
            (("Shop.both 가 뭘 지워?", "what does Shop.both delete?"), {"updates, marks as deleted": {"orders"}}),
            (("Shop.drop 이 뭘 지워?", "what does Shop.drop delete?"), {"deletes": {"orders"}}),
            (("Shop.both 가 뭘 고쳐?", "what does Shop.both change?"), {"updates": {"orders"}, "updates, marks as deleted": {"orders"}}),
            (("Shop.fix 가 뭘 지워?", "what does Shop.fix delete?"), {}),
            (("Shop.drop 을 누가 고쳤어?", "who changes Shop.drop?"), {}),
        ):
            for question in questions:
                with self.subTest(question):
                    self.assertEqual(self.lists(question), wanted)
        said = self.run_it(answer, "orders 테이블을 누가 지워?")[1]
        for line in ("**`orders ← *` 이 테이블의 행을 지우는 코드 (`deletes`): 1개 중 1개**", "**`orders ← *` 지웠다고 표시만 하는 곳 (`updates`): 2개 중 2개**", "**`orders ← *` 쓰지만 지우는지는 코드에 없는 곳 (`writes`): 1개 중 1개**",
                     "**`orders ← *` 지움 표시를 바꾸지만 켜는지 끄는지는 코드에 없는 곳 (`updates`): 1개 중 1개**", "[merge]", "[UPDATE deleted_at]", "[UPDATE deleted_at = ?]", "Orders.java:15"):
            self.assertIn(line, said)
        self.assertNotIn("종류가 나뉩니다", said)
        said = self.run_it(query, "who deletes from the orders table?")[1]
        for line in ("orders ← * deleted by (deletes): 1 of 1", "orders ← * marks as deleted, the row stays (updates): 2 of 2", "orders ← * the code does not say whether it deletes (writes): 1 of 1"):
            self.assertIn(line, said)

    def test_a_relation_stored_without_its_kind_is_said_to_be_one(self) -> None:
        commit(self.top / "api", {"src/Orders.java": SHOP})
        read = JavaTableReader.read

        def coarse(reader, *args, **more):
            use = read(reader, *args, **more)
            use.accesses = list(dict.fromkeys(replace(a, rel=direction(a.rel), said="", why="") for a in use.accesses))
            return use

        with mock.patch.object(JavaTableReader, "read", coarse):
            self.tables()
            self.bind()
        self.assertEqual(self.lists("orders 테이블을 누가 지워?"), {"writes": {"put", "fix", "hide", "back", "turn", "drop", "both", "keep"}})
        said = self.run_it(answer, "orders 테이블을 누가 지워?")[1]
        self.assertIn("**`orders ← *` 이 테이블의 행을 지우는 코드 (`deletes`): 0개**", said)
        self.assertIn("이 중 8개는 행에 무엇을 하는지 적히지 않은 관계입니다", said)

    def test_nothing_is_said_when_nothing_is_open(self) -> None:
        self.tables()
        self.bind()
        out = self.run_it(answer, QUESTION)[1]
        self.assertIn("1개 중 1개", out)
        self.assertNotIn("더 있을 수 있습니다", out)


class CodeWithoutReaderTest(unittest.TestCase):
    def test_which_files_count(self) -> None:
        files = ["a/B.kt", "a/c.GO", "a/d.sql", "a/e.java", "README.md", "vendor/x.go", "src/test/T.kt", "settings.gradle.kts", "Makefile", "a.b/no"]
        self.assertEqual(without_reader(files), {"a/B.kt": "Kotlin", "a/c.GO": "Go"})


if __name__ == "__main__":
    unittest.main()
