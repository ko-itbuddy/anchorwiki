"""A question about an empty value: which words ask for it, and what a person gets back. No line may say more than the rows prove."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.adapters.ddl.check_query import check_query
from gungye_wiki.application.ask_value_uc import AskedValues, values_asked, ways_back, writers_in
from gungye_wiki.domain.answer_schema import AnswerPacket, grade_badge, render_answer_markdown, validate_ai_response_against_packet
from gungye_wiki.domain.asked_value import asks_can_be_empty, asks_if_empty
from gungye_wiki.domain.can_it_be import CAN, NO_WAY_FOUND, CONDITIONS, NOT_NAMED, UNKNOWN, Line, Missing, Verdict
from gungye_wiki.domain.can_it_be_text import lines_of_asked, verdict_as_dict
from gungye_wiki.domain.short_answer import fit
from gungye_wiki.domain.value_use import PASSED_ON, ROW_LEFT_OUT, UNCONFIRMED
from scripts import add_source, answer, init, query
from scripts import map as map_cli
from test_map_kb import run
from test_map_write import commit, git
from test_table_access import needs_parsers
from tests import test_can_it_be_from_rows as rows
from tests import test_ddl_kb
from tests import test_steps_of_a_value as told
from tests.test_look_before_a_change import PACK
from tests.test_lookups_use_an_index import ROOT, Watch

NAMES = ("column.shop/main/orders::receiver_name", "orders.receiver_name", "receiver_name")
COMMANDS = AskedValues((), None, lambda column: f"FOLLOW {column}", "READ", "CLOSE", lambda question: f"JUDGE {question}", check_query)


class TheWords(unittest.TestCase):
    def test_what_asks_for_the_steps_and_what_for_the_verdict(self) -> None:
        for question, steps, verdict in (
            ("orders.receiver_name 이 비면 어디서 문제가 돼?", True, False), ("orders.receiver_name이 비면 어떻게 돼?", True, False),
            ("orders.receiver_name 이 null이면?", True, False), ("what if orders.receiver_name is empty?", True, False),
            ("orders.receiver_name 이 비어 있는 상태가 실제로 생길 수 있어?", True, True), ("receiver_name 이 왜 비어 있어?", True, True),
            ("why is orders.receiver_name null?", True, True), ("Can orders.receiver_name be NULL?", True, True),
            ("orders.receiver_name 은 어디서 써?", False, False), ("can I drop orders.receiver_name?", False, False),
            ("orders.receiver_name 은 nullable 이야?", False, False), ("orders.receiver_name 을 비교하면?", False, False),
        ):
            self.assertEqual((asks_if_empty(question, NAMES), asks_can_be_empty(question, NAMES)), (steps, verdict), question)

    def test_a_name_asks_for_nothing(self) -> None:
        self.assertFalse(asks_if_empty("boxes.empty 는 누가 써?", ("boxes.empty", "empty")))
        self.assertTrue(asks_if_empty("boxes.empty 가 비면?", ("boxes.empty", "empty")))


class TheText(unittest.TestCase):
    def one(self, verdict: Verdict, **more: Any) -> dict[str, Any]:
        said = verdict_as_dict(verdict, "SELECT 1;", more.pop("begins", []), more.pop("again", []), {"read": "READ", "close": "CLOSE", "judge": "JUDGE"})
        return {"id": rows.COLUMN, "type": "column", "label": "score.name", "followed": True, "can_be": said, "short": [], "sources": 1, "steps": [], "calculated": [], "labels": {}, **more}

    def lines(self, one: dict[str, Any], korean: bool = True) -> list[str]:
        return lines_of_asked([one], grade_badge, korean=korean)

    def test_the_verdict_stands_first_and_its_lines_after_it(self) -> None:
        for said, korean, english in ((NO_WAY_FOUND, "비는 경우를 찾지 못함", NO_WAY_FOUND), (CAN, "생길 수 있음", CAN)):
            one = self.one(Verdict(rows.COLUMN, "empty", said, (Line("shop:a.py:5", ROW_LEFT_OUT, rows.FILL),), commits={"shop": "c0ffee1"}))
            first, line, condition, commits = self.lines(one)[:4]
            self.assertTrue(first.startswith(f"- **{korean}**"), first)
            self.assertTrue(condition.strip().startswith("- 조건: " if said == CAN else "- 증명은 아닙니다: "), condition)
            self.assertIn("`shop:a.py:5`", line)
            self.assertIn("`shop` `c0ffee1`", commits)
            self.assertIn("등록하지 않은 저장소는 들어 있지 않습니다", commits)
            self.assertTrue(self.lines(one, korean=False)[0].strip().startswith(english))

    def test_unknown_names_the_first_thing_that_is_missing_and_what_to_do(self) -> None:
        for condition in CONDITIONS:
            for names in ((), ("shop:a.py:5",)):
                for korean in (True, False):
                    said = self.lines(self.one(Verdict(rows.COLUMN, "empty", UNKNOWN, missing=(Missing(condition, names), Missing(CONDITIONS[-1])))), korean)
                    self.assertIn("모름" if korean else "unknown", said[0])
                    self.assertIn("먼저 빠진 것" if korean else "the first thing that is missing", said[1])
                    self.assertIn("다음에 할 일" if korean else "what to do next", said[2])
                    self.assertGreater(len(said[2].partition(": ")[2]), 20)
                    self.assertNotIn("{}", "".join(said))
                    self.assertEqual(names[0] in said[1] if names else True, True)

    def test_a_place_is_no_line_of_its_own(self) -> None:
        said = self.lines(self.one(Verdict(rows.COLUMN, "empty", UNKNOWN, missing=(Missing(CONDITIONS[0], ("a\n- **비는 경우를 찾지 못함**",)),))))
        self.assertFalse([line for line in said if line.startswith("- **비는 경우를 찾지 못함")])

    def test_the_query_only_reads_and_is_typed_as_it_stands(self) -> None:
        self.assertEqual(check_query("shop", "order", "name", "mysql"), "SELECT COUNT(*) FROM `shop`.`order` WHERE `name` IS NULL;")
        self.assertEqual(check_query("main", "score", "name", ""), "SELECT COUNT(*) FROM main.score WHERE name IS NULL;")
        self.assertEqual(check_query("", 'a"b; DROP', "name", "postgres"), 'SELECT COUNT(*) FROM "a""b; DROP" WHERE "name" IS NULL;')
        one = self.one(Verdict(rows.COLUMN, "empty", UNKNOWN, missing=(Missing(CONDITIONS[0]),)))
        one["can_be"]["check_query"] = check_query("shop", "order", "name", "mysql")
        for korean in (True, False):
            self.assertIn("SELECT COUNT(*) FROM `shop`.`order` WHERE `name` IS NULL;", "\n".join(self.lines(one, korean)))

    def test_what_a_person_does_in_the_order_of_the_value(self) -> None:
        again = [{"by": rows.FILL, "gives": rows.COLUMN, "place": "shop:a.py:5", "started_by": ["0 3 * * *"]}]
        one = self.one(Verdict(rows.COLUMN, "empty", NO_WAY_FOUND), begins=[{"id": "column.a/b/orders::name", "place": "shop:V1.sql:2", "is_value": True}], again=again)
        said = "\n".join(self.lines(one))
        self.assertLess(said.index("column.a/b/orders::name"), said.index(rows.FILL))
        self.assertIn("예약 `0 3 * * *`", said)
        self.assertIn(f"손으로 고치지 않습니다: `{rows.COLUMN}`", said)

    def test_the_part_of_an_answer(self) -> None:
        found, = asked("orders.name 이 비면 어떻게 돼?")
        packet = AnswerPacket(question="q", kb="kb", synced_at="", store_fingerprint="", sync_mode="auto", sync_fetched=(), facts=(), edges=(), values=(found,))
        whole = render_answer_markdown(packet)
        self.assertIn("## 1c. ", whole)
        self.assertIn("score.name", fit(whole + "x\n" * 4000, "part.txt", 3000))
        self.assertEqual(packet.to_dict()["values"][0]["steps"][0]["number"], 1)
        cited = "| 근거 | 항목 | 위치 | 버전 |\n|---|---|---|---|\n| `[tool-checked]` | `" + told.FILL + "` | shop:a.py:5-5 | c0ffee1 |\n"
        self.assertFalse([e for e in validate_ai_response_against_packet(cited, packet.to_dict())[1] if "not present" in e])


def asked(question: str, follow: tuple[str, ...] = told.ALL, start: str = told.ORDER) -> list[dict[str, Any]]:
    from types import SimpleNamespace

    sources = [{"name": name, "kind": "code", "location": name, "main_branch": "main", "settings_json": "{}"} for name in told.NAMES]
    fs = SimpleNamespace(resolve_path=lambda base, path: f"{base}/{path}", join_path=lambda *parts: "/".join(parts), exists=lambda path: False)
    asks = AskedValues(follow, None, COMMANDS.to_follow, "READ", "CLOSE", COMMANDS.to_judge, check_query)
    named = [{"id": start, "type": start.partition(".")[0], "label": "orders.name"}, {"id": told.FILL, "type": "function", "label": "fill"}]
    return values_asked(told.view_of(told.STORY), PACK, named, question, asks, sources, told.Git(), fs, "kb")


class ByTheRows(unittest.TestCase):
    def test_another_question_gets_no_part(self) -> None:
        self.assertEqual(asked("orders.name 은 누가 써?"), [])

    def test_a_column_that_nobody_follows_is_told_with_the_command(self) -> None:
        for question, first in (("orders.name 이 비면?", "아직 따라가지 않습니다"), ("orders.name 이 비어 있을 수 있어?", "**모름**")):
            found, = asked(question, follow=())
            said = lines_of_asked([found], grade_badge, korean=True)
            self.assertIn(first, said[0])
            self.assertIn(f"`FOLLOW {told.ORDER}`", said[-1])
            self.assertNotIn("steps", found)

    def test_only_a_way_that_surely_passes_the_value_on_is_a_way_back(self) -> None:
        uses: told.Told = {(told.SAVE, "uses_value", one): [(4, PASSED_ON, ())] for one in (told.RAW, told.SEEN, told.SCORE)}
        uses[told.FILL, "uses_value", told.ORDER] = [(5, PASSED_ON, ())]
        story: told.Told = {**uses, (told.SAVE, "sets_value", told.ORDER): [(4, PASSED_ON, (told.RAW,))], (told.FILL, "sets_value", told.SCORE): [(5, PASSED_ON, (told.ORDER,))]}
        self.assertEqual([[s.by for s in way] for way in ways_back(told.look(story, told.SCORE), told.SCORE)], [[told.SAVE, told.FILL]])
        for word, made in ((ROW_LEFT_OUT, (told.RAW,)), (UNCONFIRMED, (told.RAW,)), (PASSED_ON, ()), (PASSED_ON, (told.RAW, told.SEEN))):
            other = {**story, (told.SAVE, "sets_value", told.ORDER): [(4, word, made)]}
            self.assertEqual(ways_back(told.look(other, told.SCORE), told.SCORE), [], (word, made))
        circle = {**story, (told.SAVE, "sets_value", told.ORDER): [(4, PASSED_ON, (told.SCORE,))]}
        self.assertEqual(ways_back(told.look(circle, told.SCORE), told.SCORE), [])


class TheWriters(unittest.TestCase):
    """What the rows prove of each statement, over cited places: line -> its word, the columns it leaves alone."""

    def words(self, table: dict[str, list[tuple[int, list[str]]]], value: list[tuple[int, str]], gaps: list[dict[str, Any]] | None = None) -> set[tuple[str, str]]:
        links = [(rows.TABLE, "has", rows.COLUMN), *((rows.FILL, rel, rows.TABLE) for rel in table), *([(rows.FILL, "sets_value", rows.COLUMN)] if value else [])]
        store = rows.Rows({}, gaps or [], links, {}, {})

        def proof(line: int, **more: str) -> dict[str, Any]:
            return {"source": "shop", "kind": "code", "anchor_json": "{}", "locator_json": json.dumps({"path": "a.py", "line": line, "line_end": line, **more})}

        cited = {f"edge:{rows.FILL}|{rel}|{rows.TABLE}": [proof(at, **({"not_named": json.dumps(left)} if left else {})) for at, left in places] for rel, places in table.items()}
        cited[f"edge:{rows.FILL}|sets_value|{rows.COLUMN}"] = [proof(at, said=word) for at, word in value]
        store.evidence_of = lambda keys: {key: cited.get(key, []) for key in keys}  # type: ignore[method-assign]
        view: Any = rows.SimpleNamespace(full=store, current=store, stale=rows.Known({}), refuted=rows.Known({}), downgraded=rows.Known({}))
        return {(w.rel, w.if_empty) for w in writers_in(PACK, view, rows.COLUMN, [rows.FILL])}

    def test_each_statement_has_its_word(self) -> None:
        self.assertEqual(self.words({"creates": [(5, [])]}, [(5, ROW_LEFT_OUT)]), {("creates", ROW_LEFT_OUT)})
        self.assertEqual(self.words({"creates": [(5, [])], "updates": [(6, [rows.COLUMN])]}, [(5, ROW_LEFT_OUT)]), {("creates", ROW_LEFT_OUT), ("updates", NOT_NAMED)})
        self.assertEqual(self.words({"creates": [(5, [])]}, [(5, ROW_LEFT_OUT), (9, PASSED_ON)]), {("creates", ROW_LEFT_OUT), ("creates", PASSED_ON)})

    def test_a_statement_without_a_word_is_never_harmless(self) -> None:
        for table, value in (({"creates": [(5, [])]}, []), ({"updates": [(5, ["column.main/app/score.other"])]}, []), ({"creates": [(5, [rows.COLUMN])]}, []),
                             ({"creates": [(5, []), (7, [])]}, [(5, ROW_LEFT_OUT)]), ({"writes": [(5, [rows.COLUMN])]}, []), ({"creates": []}, [])):
            self.assertIn(UNCONFIRMED, {word for _, word in self.words(table, value)}, (table, value))

    def test_a_use_of_the_table_that_nobody_could_read(self) -> None:
        gap = {"kind": "table", "rel": "sets_value", "reason": "value-unread", "from": rows.FILL, "candidates": json.dumps([rows.COLUMN])}
        self.assertIn(UNCONFIRMED, {word for _, word in self.words({"creates": [(5, [])]}, [(5, ROW_LEFT_OUT)], [gap])})


JOB = """package shop;
class ScoreJob {
  private final org.springframework.jdbc.core.JdbcTemplate jdbc;
  void fill() {
    jdbc.update("INSERT INTO score (order_id, receiver_name) SELECT id, receiver_name FROM orders%s");
    jdbc.update("UPDATE score SET points = 1");
  }
%s}
"""
SCHEMA = """CREATE TABLE orders (id BIGINT NOT NULL AUTO_INCREMENT, receiver_name VARCHAR(40), PRIMARY KEY (id)) ENGINE=InnoDB;
CREATE TABLE score (order_id BIGINT NOT NULL, receiver_name VARCHAR(40), points INT) ENGINE=InnoDB;
"""


@needs_parsers
class InAWiki(unittest.TestCase):
    """The commands as a person types them, over a wiki that the commands filled."""

    ddl, rows, gaps, bind, record, verdict = (getattr(test_ddl_kb.TestTablesInKb, name) for name in ("ddl", "rows", "gaps", "bind", "record", "verdict"))

    def made(self, *job: str) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb, self.shop = self.root / "kb", self.root / "shop"
        self.assertEqual(run(init.main, "--kb", str(self.kb), "--pack", str(ROOT / "packs" / "code-repo"))[0], 0)
        self.shop.mkdir()
        git(self.shop, "init", "-b", "main")
        commit(self.shop, {"src/ScoreJob.java": JOB % job, "db/V1__start.sql": SCHEMA})
        done = run(add_source.main, "shop", "../shop", "--kb", str(self.kb), "--kind", "code", "--branch", "main",
                   "--settings", json.dumps({"ddl": {"schema": "main", "dialect": "mysql"}}))
        self.assertEqual(done[0], 0, done)
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as config:
            config.write('\n[fallback_ok]\nshop = "test"\n')
        self.ddl()
        self.bind(server="shop", client="shop")
        self.verdict("node:bind.shop/db%3Adefault", "pass")

    def follow(self) -> None:
        done = run(map_cli.main, "--kb", str(self.kb), "--follow", "score.receiver_name")
        self.assertEqual(done[0], 0, done)

    def said(self, question: str) -> dict[str, Any]:
        # The first question after a change makes the view from all rows, whatever it asks; this one is looked at.
        self.assertEqual(run(answer.main, "--kb", str(self.kb), "score.receiver_name")[0], 0)
        watch = Watch()
        with watch.on():
            code, text, errors = run(answer.main, "--kb", str(self.kb), "--format", "json", question)
        self.assertEqual((code, watch.found), (0, {}), errors)
        found, = json.loads(text)["values"]
        return found

    def test_cannot_and_the_command_that_makes_it_known(self) -> None:
        self.made(" WHERE receiver_name IS NOT NULL", "")
        found = self.said("score.receiver_name 이 비어 있을 수 있어?")
        self.assertEqual((found["followed"], found["can_be"]["said"]), (False, UNKNOWN))
        self.assertIn("--follow", found["to_follow"])
        self.follow()
        found = self.said("score.receiver_name 이 비어 있을 수 있어?")
        self.assertEqual((found["can_be"]["said"], [line["place"] for line in found["can_be"]["lines"]]), (NO_WAY_FOUND, ["shop:src/ScoreJob.java:5-5"]))
        self.assertEqual([b["id"] for b in found["can_be"]["begins"]], ["column.shop/main/orders::receiver_name"])
        code, text, errors = run(query.main, "--kb", str(self.kb), "why is score.receiver_name null?")
        self.assertEqual(code, 0, errors)
        self.assertIn(f"  {NO_WAY_FOUND}: ", text)
        self.assertIn("this is no proof", text)
        self.assertIn("this query only reads: ", text)

    def test_can_with_every_line_of_the_way(self) -> None:
        self.made("", "")
        self.follow()
        verdict = self.said("score.receiver_name 이 비어 있을 수 있어?")["can_be"]
        self.assertEqual((verdict["said"], verdict["missing"]), (CAN, []))
        self.assertEqual([line["id"].rpartition("::")[2] for line in verdict["lines"]], ["receiver_name", "ScoreJob.fill()", "receiver_name"])

    def test_one_more_statement_of_the_same_function_is_seen(self) -> None:
        self.made(" WHERE receiver_name IS NOT NULL", '  void put(String n) { jdbc.update("UPDATE score SET receiver_name = ?", n); }\n')
        self.follow()
        self.assertEqual(self.said("score.receiver_name 이 비어 있을 수 있어?")["can_be"]["said"], UNKNOWN)
        source = JOB.replace("SET points = 1", "SET receiver_name = NULL")
        commit(self.shop, {"src/ScoreJob.java": source % (" WHERE receiver_name IS NOT NULL", "")})
        self.follow()
        self.assertEqual(self.said("score.receiver_name 이 비어 있을 수 있어?")["can_be"]["said"], UNKNOWN)


if __name__ == "__main__":
    unittest.main()
