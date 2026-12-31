"""The quick search: the word tables of the wiki first, then the rows, and the wide search beside it unchanged. All names are invented."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from gungye_wiki.adapters.store.bigram import match_expr  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.application import wide_uc, words_first_uc  # noqa: E402
from gungye_wiki.domain.alignment import Expansion  # noqa: E402
from gungye_wiki.domain.themes import Place  # noqa: E402
from gungye_wiki.domain.grouping import Group  # noqa: E402
from scripts import add_source as add_source_cli  # noqa: E402
from scripts import answer as answer_cli  # noqa: E402
from scripts import build as build_cli  # noqa: E402
from scripts import fetch as fetch_cli  # noqa: E402
from scripts import ingest as ingest_cli  # noqa: E402
from scripts import init as init_cli  # noqa: E402
from scripts import query as query_cli  # noqa: E402
from tests.test_groups_store import A, B, C, D, GroupCase, node  # noqa: E402
from tests.test_peers import run  # noqa: E402


class ExpressionTest(unittest.TestCase):
    def test_no_word_of_a_question_becomes_an_operator(self) -> None:
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.execute("CREATE VIRTUAL TABLE t USING fts5(a, tokenize = 'unicode61')")
            conn.execute("INSERT INTO t VALUES ('plain near text')")
            for asked in ('"', 'a" OR "b', "AND", "refund AND", "*", "re*", "NEAR(a b)", "a:b", "-a", "^a", "(", "it's", "환불\" OR a:*", ""):
                with self.subTest(asked=asked):
                    expression = match_expr([asked], longer_from=3)
                    self.assertRegex(expression, r'^("[^"*:()^]+"\*?( OR (?=")|$))*$')
                    if expression:
                        conn.execute("SELECT * FROM t WHERE t MATCH ?", (expression,)).fetchall()

    def test_only_a_longer_latin_word_may_go_on(self) -> None:
        self.assertEqual(match_expr(["is", "tax", "환불"], longer_from=3), '"is" OR "tax"* OR "환불"')
        self.assertEqual(match_expr(["is"]), '"is"*')


class QuickTest(GroupCase):
    def ready(self) -> None:
        self.group(lambda nodes, edges, seed=0: ("by-file", "1", [Group("reading", "reading", (A, D)), Group("rest", "rest", (B, C))]))
        self.assertEqual(self.cli(build_cli)[0], 0)

    def quick(self, question: str, *more: str) -> str:
        code, said = self.cli(query_cli, question, "--quick", *more)
        self.assertEqual(code, 0, said)
        return said

    def file(self, sql: str) -> str:
        path = Path(self.kb) / "select.sql"
        path.write_text(sql, encoding="utf-8")
        return str(path)

    def test_a_word_of_the_wiki_leads_to_the_row_and_is_named(self) -> None:
        said = self.quick("주문은 어디서 해?")  # no row holds it; the word tables of this KB join it to `order`
        self.assertRegex(said.splitlines()[0], r"^\[words\] added by the word tables of this wiki: .*\border\b")
        self.assertIn(A, said)
        said = self.quick("재고")
        self.assertIn("added nothing; the skill `build-terms` fills them", said.splitlines()[0])
        self.assertIn("RESULT: nothing found", said)
        self.assertRegex(said, r"(?m)^RESULT: nothing found .* go on with .*without --quick")

    def test_a_plural_finds_what_the_plain_word_finds(self) -> None:
        plain, plural = self.quick("where is an order handled?"), self.quick("where are orders handled?")
        self.assertIn("주문", plain.splitlines()[0])
        self.assertEqual(plain.splitlines()[0], plural.splitlines()[0])
        self.assertIn(A, plural)

    def test_an_ending_goes_only_when_the_wiki_has_the_word_without_it(self) -> None:
        has = {"query": False, "address": False, "price": False, "cancel": False, "news": False, "new": False, "refunds": False, "refund": True}

        def forms(*words: str) -> list[str]:
            return words_first_uc._with_plain_forms(words, lambda some: {w: named for w, named in has.items() if w in some})

        self.assertEqual(forms("queries", "i", "환불"), ["queries", "환불", "query"])
        self.assertEqual(forms("address", "status", "this"), ["address", "status", "this"])
        self.assertEqual(forms("news", "refunds"), ["news", "refunds", "refund"])  # `refund` names a concept
        self.assertEqual(forms("addresses", "pricing", "canceled"), ["addresses", "pricing", "canceled", "address", "price", "cancel"])

    def test_the_store_knows_whole_words_and_names_of_concepts(self) -> None:
        self.assertEqual(self.cli(build_cli)[0], 0)
        store = SqliteStore(str(Path(self.kb) / "kb.db"))
        self.assertEqual(store.known_words(["orders", "order", "ord", "addres", "NEAR", '"', "users"]), {"orders": False, "order": True, "users": False})

    def test_a_row_with_a_key_in_its_name_stands_once(self) -> None:
        name, key = "app/lamp token=" + "Zq7" * 9 + ".py", "rule.lamp token=" + "Zq7" * 9
        found = wide_uc.Wide(
            places=(Place(name, (key,), True, False),), total=1, themes=(), heads={}, rows={key: {"id": key, "confidence": "heuristic"}}, at={}, status={}, selected=1)
        quick = words_first_uc.Quick(places=((name, (key,)),), rows={key: {"id": key, "confidence": "heuristic"}}, status={}, added=(), match="")
        hidden = wide_uc._hidden(found)
        self.assertNotEqual(hidden.places[0].rows, (key,))  # so the next line tries something
        self.assertEqual(words_first_uc.joined(quick, hidden), [(name, (key,), "sql and words")])

    def test_a_module_stands_with_its_file(self) -> None:
        self.tool(node("mod.app/orders.py", "module", path="orders.py"))
        self.ready()
        said = self.quick("orders", "--global", "--global-sql", self.file("SELECT 'mod.app/orders.py'"))
        self.assertEqual(len(re.findall(r"(?m)^\d+\. \S*app/orders\.py ", said)), 1, said)
        self.assertIn("mod.app/orders.py", said)

    def test_it_needs_no_groups_and_the_wide_search_is_not_asked(self) -> None:
        with mock.patch.object(words_first_uc, "search_wide", side_effect=AssertionError("asked")):
            said = self.quick("orders")
        self.assertRegex(said, r"app/orders\.py \(words\)")
        self.assertIn("they are no evidence: ask for one by its id", said)

    def test_the_printed_expression_runs_in_a_select(self) -> None:
        self.ready()
        expression = re.search(r"^\[match\] [^:]*: (.*)$", self.quick("orders"), re.M)
        assert expression
        sql = f"SELECT k.id FROM node_fts JOIN node_fts_key k ON k.docid = node_fts.rowid WHERE node_fts MATCH '{expression.group(1)}'"
        said = self.quick("orders", "--global", "--global-sql", self.file(sql))
        self.assertNotIn("did not run", said)
        self.assertRegex(said, r"app/orders\.py \(sql( and group)? and words\)")

    def test_both_searches_stand_in_one_list(self) -> None:
        self.ready()
        said = self.quick("orders", "--global", "--global-sql", self.file(f"SELECT '{D}'"))
        listed = said.split("[themes]")[0]
        self.assertRegex(listed, r"(?m)^1\. .*app/users\.py \(sql")
        self.assertRegex(listed, r"(?m)^2\. .*app/orders\.py \(.*words\)")
        self.assertIn("calculated groups, not evidence", said)
        self.assertEqual(said.count("RESULT: "), 1)

    def test_the_wide_search_answers_as_without_it(self) -> None:
        self.ready()
        seen = []
        real = wide_uc.search_wide

        def keep(*args, **more):
            seen.append(real(*args, **more))
            return seen[-1]

        asked = ("orders", "--global", "--global-words", "read", "--global-sql", self.file(f"SELECT '{D}' UNION ALL SELECT '{A}'"))
        with mock.patch.object(words_first_uc, "search_wide", side_effect=keep):
            alone, beside = self.cli(query_cli, *asked), self.cli(query_cli, *asked, "--quick")
        self.assertEqual((alone[0], beside[0]), (0, 0), beside[1])
        self.assertEqual(seen[0], seen[1])
        self.assertTrue(alone[1].startswith(wide_uc.wide_text(seen[0])), alone[1])

    def test_a_pack_without_groups_leaves_the_words(self) -> None:
        with mock.patch.object(words_first_uc, "GROUPS", "no such relation"):
            said = self.quick("orders", "--global", "--global-sql", self.file(f"SELECT '{D}'"))
        self.assertIn("[note] --global was not asked: the pack of this KB has no calculated groups", said)
        self.assertRegex(said, r"app/orders\.py \(words\)")

    def test_the_places_of_the_words_stay_when_the_wide_search_has_no_answer(self) -> None:
        key = "token=" + "0a1b2c3d" * 4  # invented
        alone = [line for line in self.quick("orders").splitlines() if re.match(r"\d+\. |   - ", line)]
        self.assertTrue(alone)
        for grouped in (False, True):
            if grouped:
                self.ready()
                self.tool(node("fn.app/orders.py::extra"))  # now the groups are old
                alone = [line for line in self.quick("orders").splitlines() if re.match(r"\d+\. |   - ", line)]
            for sql in (None, "SELECT nothing FROM nowhere", "SELECT 'no such row'", f'SELECT id FROM "{key}"'):
                with self.subTest(grouped=grouped, sql=sql):
                    more = ("--global-sql", self.file(sql)) if sql else ()
                    said = self.quick("orders", "--global", *more)
                    self.assertRegex(said, r"(?m)^\[note\] --global gave no answer: .*the groups cannot be used")
                    self.assertEqual([line for line in said.splitlines() if re.match(r"\d+\. |   - ", line)], alone)
                    self.assertNotIn(key, said)
                    nothing = self.quick("zzqx", "--global", *more)
                    self.assertIn("[note] --global gave no answer: ", nothing)
                    self.assertIn("RESULT: nothing found", nothing)
                    code, refused = self.cli(query_cli, "orders", "--global", *more)  # without --quick it is refused as ever
                    self.assertEqual(code, 2, refused)
                    self.assertIn("FAIL query ", refused)
                    self.assertNotIn(key, refused)

    def test_a_refusal_names_no_key_that_was_typed(self) -> None:
        key = "token=" + "0a1b2c3d" * 4  # invented
        plan = Path(self.kb) / "plan.json"
        plan.write_text(json.dumps({"steps": [{"op": key}]}), encoding="utf-8")
        for name, command in (("query", query_cli), ("answer", answer_cli)):
            for args in (("orders", "--type", key), ("orders", "--group", key), ("--plan", str(plan))):
                with self.subTest(command=name, args=args[-2]):
                    code, said = self.cli(command, *args)
                    self.assertEqual(code, 2, said)
                    self.assertIn(f"FAIL {name} ", said)
                    self.assertNotIn(key, said)

    def test_what_it_does_not_heed_is_refused(self) -> None:
        self.ready()
        for args in (("--quick",), ("orders", "--quick", "--confidence", "heuristic"), ("orders", "--quick", "--global-sql", self.file("SELECT 1")), ("orders", "--quick", "--limit", "0")):
            with self.subTest(args=args):
                self.assertEqual(self.cli(query_cli, *args)[0], 2)

    def test_of_many_rows_that_weigh_the_same_those_with_the_words_are_taken(self) -> None:
        linked = Expansion(["drop"], [], {A: 1.0, B: 1.0, C: 1.0, D: 1.0})
        with mock.patch.object(words_first_uc, "expand", return_value=linked), mock.patch.object(words_first_uc, "MOST_ROWS", 1):
            said = self.quick("drop")
        self.assertIn(D, said)  # by its id it would come last
        self.assertNotIn(A, said)

    def test_a_refuted_row_is_not_shown(self) -> None:
        self.assertIn(A, self.quick("orders"))
        self.refute(f"node:{A}")
        said = self.quick("orders")
        self.assertNotIn(A, said)
        self.assertIn(B, said)


class PassagesTest(unittest.TestCase):
    """The quick search of wikis whose documents hold what no row says."""

    def wiki(self, pack: str, **texts: str) -> str:
        top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(top / "c"), GUNGYE_WIKI_CACHE_DIR=str(top / "k")))
        docs = top / "docs"
        docs.mkdir()
        for name, text in texts.items():
            (docs / f"{name}.md").write_text(text, encoding="utf-8")
        kb = str(top / "kb")
        for command, *args in ((init_cli, "--pack", str(ROOT / "packs" / pack)), (add_source_cli, "notes", str(docs), "--kind", "doc"), (fetch_cli,), (ingest_cli,), (build_cli,)):
            code, said = run(command, *args, "--kb", kb)[:2]
            self.assertEqual(code, 0, said)
        return kb

    def quick(self, kb: str, question: str, *more: str) -> str:
        code, said = run(query_cli, question, "--quick", *more, "--kb", kb)[:2]
        self.assertEqual(code, 0, said)
        return said

    def test_a_wiki_of_texts_alone_names_document_heading_and_line(self) -> None:
        many = "# Yard\n\n" + "\n".join(f"## Bay {i}\n\nLamp number {i} hangs here.\n" for i in range(12))
        kb = self.wiki("policy-docs", shed="# Shed\n\n## Winter\n\nClose the door.\nThe kettle freezes in January.\n", yard=many)
        said = self.quick(kb, "Where does the kettle freeze?")
        self.assertRegex(said, r"(?m)^1\. notes:shed\.md # .*Winter.*: The kettle freezes in January\.$")
        self.assertIn("RESULT: passages found", said)
        self.assertNotIn("nothing found", said)
        few = re.findall(r"(?m)^\d+\. notes:yard\.md", self.quick(kb, "lamp"))
        self.assertEqual(len(few), words_first_uc.PASSAGES_ALONE)
        self.assertEqual(len(re.findall(r"(?m)^\d+\. notes:", self.quick(kb, "lamp", "--limit", "2"))), 2)
        said = self.quick(kb, "zeppelin")
        self.assertRegex(said, r"(?m)^RESULT: nothing found .* go on with .*without --quick")
        self.assertNotIn("[passages]", said)

    def test_a_key_in_a_passage_is_masked_before_its_line_is_cut(self) -> None:
        key = "Zq7" * 9
        store = mock.Mock()
        store.evidence.return_value = []
        for before in range(60, 140, 7):
            hit = {"chunk_id": "chk.1", "source": "notes", "locator_json": json.dumps({"doc_id": f"a token={key}.md", "section": f"token={key}"}), "text": "x" * before + f" token={key}"}
            said = words_first_uc.quick_text(store, words_first_uc.Quick(places=(), rows={}, status={}, added=(), match="", passages=(hit,)), 5)
            self.assertIn("[passages]", said)
            self.assertNotIn("Zq7Zq7", said)

    def test_passages_stand_after_the_places_and_only_of_other_documents(self) -> None:
        def hit(n: int, doc: str) -> dict[str, str]:
            return {"chunk_id": f"chk.{n}", "source": "notes", "locator_json": json.dumps({"doc_id": doc, "section": "Lamps"}), "text": f"Lamp {n}"}

        cited = {"source": "notes", "locator_json": json.dumps({"doc_id": "rules.md", "section": "Oil"})}
        store = mock.Mock()
        store.evidence_of.side_effect = lambda keys: {key: [cited] for key in keys}
        quick = words_first_uc.Quick(
            places=tuple((f"rule.{n}", (f"rule.{n}",)) for n in range(4)), rows={f"rule.{n}": {"id": f"rule.{n}", "confidence": "heuristic"} for n in range(4)},
            status={"chk.2": "changed"}, added=(), match="", passages=(hit(1, "rules.md"), *(hit(n, "other.md") for n in range(2, 9))))
        said = words_first_uc.quick_text(store, quick, 20)
        places, passages = said.split("[passages]")
        self.assertEqual(len(re.findall(r"(?m)^\d+\. rule\.\d \(words\)", places)), 4)
        self.assertEqual(re.findall(r"(?m)^\d+\. (.*)$", passages), [f"{old}notes:other.md # Lamps: Lamp {n}" for n, old in ((2, "[changed] "), (3, ""), (4, ""))])
        self.assertIn("RESULT: places found", passages)


if __name__ == "__main__":
    unittest.main()
