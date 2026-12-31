"""The conditions of a search hold for passages of the originals as for rows, wherever a passage is taken from."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from scripts import add_source, answer, build, fetch, ingest, init, query, record  # noqa: E402
from asking import decisions_in  # noqa: E402
from gungye_wiki.adapters.clock import SystemClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.application.fetch_uc import STAMP_REL  # noqa: E402
from gungye_wiki.application.query_uc import QueryOutcome, execute_query  # noqa: E402
from gungye_wiki.domain.filters import Where, read_where  # noqa: E402
from gungye_wiki.domain.logical_form import PlanStep, QueryPlan  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from test_peers import run  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
MENU, HOURS = "4000 won", "nine to six"  # what only the one passage and only the other says
RULE = "rule.hours"

# Every option of query.py that chooses what is found: its arguments, whether the passage of the menu meets it,
# and how many passages are then said to be left out. The one rule cites the passage on the hours, and none cites the menu.
CONDITIONS = {
    "--type": (["--type", "policy_rule"], False, 1),
    "--category": (["--category", "doc"], False, 1),
    "--only": (["--only", "doc"], False, 1),
    "--exclude-category": (["--exclude-category", "code"], False, 1),
    "--source": (["--source", "other"], False, 0),  # the source of a passage is its own: nothing to judge
    "--exclude-source": (["--exclude-source", "docs"], False, 0),  # the source of a passage is its own: nothing to judge
    "--confidence": (["--confidence", "heuristic"], False, 1),
    "--reviewed": (["--reviewed", "no"], False, 1),
    "--state": (["--state", "open"], False, 1),
    "--group": (["--group", "g"], False, 1),
    "--in-force": (["--in-force"], False, 1),
    "--where": (["--where", "doc_id = hours.md"], False, 1),
    "--created-since": (["--created-since", "2020-01-01"], True, 0),  # the day it was put in is its own
    "--created-until": (["--created-until", "2020-01-01"], False, 0),
    "--updated-since": (["--updated-since", "2020-01-01"], False, 1),  # outside git nobody knows when the original changed
    "--updated-until": (["--updated-until", "2099-01-01"], False, 1),
    "--include-unknown": (["--updated-since", "2020-01-01", "--include-unknown"], True, 0),
    "--since": (["--since", "2020-01-01"], False, 1),
    "--until": (["--until", "2099-01-01"], False, 1),
}
# These say how to search or how to show, and choose nothing.
OTHERS = {
    "--offline", "--select", "--topic",
    "--help", "--debug", "--plan", "--kb", "--no-align", "--sync", "--include-stale", "--include-refuted", "--global", "--quick", "--global-words", "--global-sql",
    "--deleted", "--deleted-since", "--deleted-until", "--group-of", "--json", "--tz", "--sort", "--desc", "--asc", "--limit", "--after", "--relations",
}


def options_of(command) -> set[str]:  # noqa: ANN001
    """The long options that the command reads, taken from its own parser."""
    seen: list[argparse.ArgumentParser] = []

    def stop(parser: argparse.ArgumentParser, *_: object, **__: object) -> None:
        seen.append(parser)
        raise SystemExit(0)

    with mock.patch.object(argparse.ArgumentParser, "parse_args", stop):
        run(command)
    return {option for action in seen[0]._actions for option in action.option_strings if option.startswith("--")}


class CommandTest(unittest.TestCase):
    """A menu with a price, a document on working hours, and one rule on working hours that no passage of the menu is linked to."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(top / "c"), GUNGYE_WIKI_CACHE_DIR=str(top / "k")))
        docs, other = top / "docs", top / "other"
        docs.mkdir()
        other.mkdir()
        (docs / "menu.md").write_text("# Menu\n\n## Rye\n\nThe rye loaf has a price of 4000 won in opening hours.\n", encoding="utf-8")
        (docs / "hours.md").write_text("# Hours\n\n## Work\n\nStaff work from nine to six.\n", encoding="utf-8")
        (other / "note.md").write_text("# Note\n\n## Door\n\nThe zebra door stays shut.\n", encoding="utf-8")
        cls.kb = str(top / "kb")
        rule = {"id": RULE, "type": "policy_rule", "label": "working hours", "summary": "no price change outside the shift",
                "attrs_json": {"doc_id": "hours.md"}, "origin": "agent", "confidence": "heuristic"}
        for command, *args in (
            (init, "--pack", str(ROOT / "packs/code-repo")), (add_source, "docs", str(docs), "--kind", "doc"),
            (add_source, "other", str(other), "--kind", "doc"), (fetch,), (ingest,), (build,),
            (record, "node", "--json", json.dumps(rule), "--evidence", "docs:hours.md:Work"), (build,),
        ):
            code, out = run(command, *args, "--kb", cls.kb)[:2]
            if code:
                raise AssertionError((command.__name__, code, out))

    def query(self, *args: str) -> str:
        # A calculated group needs a grouper and code; here one group holds the rule.
        with mock.patch("gungye_wiki.application.view_uc.rows_in", return_value=("g", frozenset({RULE}))):
            code, out = run(query, *args, "--kb", self.kb)[:2]
        self.assertEqual(code, 0, out)
        return out

    def answer(self, *args: str) -> dict:
        code, out = run(answer, *args, "--format", "json", "--kb", self.kb)[:2]
        self.assertEqual(code, 0, out)
        return json.loads(out[out.index("{"):])

    @staticmethod
    def left_out(text: str) -> int:
        return sum(int(line.split()[0]) for line in text.splitlines() if " passage(s) of the originals " in line)

    def condition_line(self, *args: str) -> str:
        return next(line for line in self.answer(*args)["about"] if line.startswith("거른 조건: "))

    def test_every_condition_option_of_query_has_a_case(self) -> None:
        self.assertEqual(options_of(query) - OTHERS - set(CONDITIONS), set(), "a new option needs a case here: does it hold for passages too?")
        self.assertEqual(set(CONDITIONS) - options_of(query), set())

    def test_no_passage_comes_out_that_does_not_meet_the_conditions(self) -> None:
        self.assertIn(MENU, self.query("rye price"))
        for option, (args, meets, left) in CONDITIONS.items():
            with self.subTest(option):
                out = self.query("rye price", *args)
                self.assertEqual(MENU in out, meets, out)
                self.assertEqual(self.left_out(out), left, out)

    def test_the_passage_that_a_row_cites_meets_what_the_row_meets(self) -> None:
        out = self.query("rye price", "--type", "policy_rule")
        self.assertIn(HOURS, out)
        self.assertNotIn(MENU, out)
        out = self.query("rye working hours price", "--type", "policy_rule")  # the words find the cited passage too
        self.assertIn("chunk(s)", out)
        self.assertIn(HOURS, out)
        self.assertNotIn(MENU, out)
        self.assertEqual(self.left_out(out), 1, out)  # the menu, and not the cited passage

    def test_the_answer_shows_no_passage_that_does_not_meet_the_conditions(self) -> None:
        found = self.answer("rye price", "--type", "policy_rule")
        self.assertEqual([f["id"] for f in found["facts"] if MENU in f["summary"]], [])
        self.assertEqual(found["filter"][0]["passages"], 1)

    def test_the_line_on_the_conditions_keeps_rows_and_passages_apart(self) -> None:
        for name, args, numbers in (
            ("both", ["rye price", "--source", "docs"], "(기록된 행 1건, 문서 문단 1건)"),
            ("only rows", ["zebra", "--type", "policy_rule"], "(기록된 행 1건, 문서 문단 0건)"),
            ("only passages", ["zebra", "--source", "other"], "(기록된 행 0건, 문서 문단 1건)"),
            ("none", ["quartz", "--source", "other"], "(기록된 행 0건, 문서 문단 0건)"),
        ):
            with self.subTest(name):
                line = self.condition_line(*args)
                self.assertTrue(line.startswith("거른 조건: ") and line.endswith(numbers), line)


class StepsTest(unittest.TestCase):
    """Passage `menu` is linked to no row, `near` to a function beside the rule, `hours` is cited by the rule."""

    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        stamp = self.folder / STAMP_REL
        stamp.parent.mkdir()
        stamp.write_text(json.dumps({"docs": SystemClock().now().isoformat()}), encoding="utf-8")
        rows = Rows.empty()
        rows.upsert("source", {"name": "docs", "kind": "doc", "location": "docs", "main_branch": None, "settings_json": "{}"})
        for nid, kind, label, attrs in ((RULE, "policy_rule", "working hours", {"doc_id": "hours.md"}), ("fn.open", "function", "open_shop", {"path": "x.py", "symbol": "open_shop"})):
            rows.upsert("node", {"id": nid, "type": kind, "label": label, "summary": "", "attrs_json": json.dumps(attrs), "origin": "agent", "confidence": "heuristic"})
        rows.upsert("edge", {"src": RULE, "rel": "documents", "dst": "fn.open", "origin": "agent", "confidence": "heuristic"})
        for key, text in (("menu", "rye price in opening hours"), ("near", "the door opens first"), ("hours", "staff from nine to six")):
            place = json.dumps({"doc_id": f"{key}.md", "section": key}, sort_keys=True, separators=(",", ":"))
            rows.upsert("chunk", {"chunk_id": key, "source": "docs", "locator_json": place, "anchor_json": "{}", "parent_id": None, "text": text})
            if key == "hours":
                rows.upsert("evidence", {"row_key": f"node:{RULE}", "seq": 1, "kind": "doc", "source": "docs", "locator_json": place, "anchor_json": "{}"})
        rows.upsert("chunk_node", {"chunk_id": "near", "node_id": "fn.open", "origin": "agent", "confidence": "heuristic"})
        self.store = SqliteStore(str(self.folder / "index.sqlite"))
        self.store.rebuild(rows, PACK, "x")

    def ask(self, question: str, where: Where = Where(), steps: tuple[PlanStep, ...] = ()) -> QueryOutcome:
        done = execute_query(
            decisions=decisions_in(self.store, PACK),
            fs=LocalFS(), codec=WikiCodec(), store=self.store, clock=SystemClock(), pack=PACK, evidence_adapters={}, kb_dir=str(self.folder),
            dump_dir=str(self.folder), check_store_fresh=False, question=question, where=where,
            plan=QueryPlan(question, steps) if steps else None,
        )
        self.assertTrue(done.ok, done.errors)
        return done

    @staticmethod
    def passages(done: QueryOutcome) -> set[str]:
        return {c["chunk_id"] for data in done.bundle.values() for c in (*data.get("chunk_hits", ()), *data.get("items", ())) if "chunk_id" in c}

    def test_a_passage_of_a_row_beside_the_one_found_is_left_out(self) -> None:
        self.assertIn("near", self.passages(self.ask("working hours")))
        done = self.ask("working hours", read_where(PACK, types="policy_rule"))
        self.assertEqual(self.passages(done), {"hours"})
        self.assertEqual(done.filtered[0].passages, 2)  # `menu` and `near`; `hours` is shown and so not counted

    def test_the_conditions_of_a_plan_step_hold_for_the_steps_behind_it(self) -> None:
        def steps(**seed: object) -> tuple[PlanStep, ...]:
            return (PlanStep("Seed", {"text": "working hours", **seed}, "s1"), PlanStep("Expand", {"var": "s1"}, "s2"),
                    PlanStep("Chunks", {"var": "s2"}, "s3"), PlanStep("Output", {"vars": ["s3"]}, "o"))

        self.assertIn("near", self.passages(self.ask("working hours", steps=steps())))
        done = self.ask("working hours", steps=steps(where=["doc_id = hours.md"]))
        self.assertEqual(self.passages(done), {"hours"})

    def test_the_search_for_the_question_of_a_plan_holds_the_conditions(self) -> None:
        steps = (PlanStep("Seed", {"text": "quartz"}, "s1"), PlanStep("Chunks", {"var": "s1"}, "s2"), PlanStep("Output", {"vars": ["s2"]}, "o"))
        self.assertEqual(self.passages(self.ask("rye price", steps=steps)), {"menu"})
        done = self.ask("rye price", read_where(PACK, types="policy_rule"), steps)
        self.assertEqual(self.passages(done), set())
        self.assertEqual(done.filtered[0].passages, 1)


class EverydayTableTest(unittest.TestCase):
    """Two tables are called `order`, a word of everyday talk; their labels say more than the word."""

    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        rows = Rows.empty()
        for schema in ("shop", "crm"):
            rows.upsert("node", {"id": f"table.{schema}/order", "type": "table", "label": f"order ({schema})", "summary": "one row for each purchase",
                                 "attrs_json": json.dumps({"database": "main", "schema": schema}), "origin": "agent", "confidence": "heuristic"})
        rows.upsert("node", {"id": "fn.order", "type": "function", "label": "send (letters)", "summary": "", "attrs_json": json.dumps({"path": "x.py", "symbol": "send"}),
                             "origin": "agent", "confidence": "heuristic"})
        self.store = SqliteStore(str(self.folder / "index.sqlite"))
        self.store.rebuild(rows, PACK, "x")

    def called(self, question: str) -> dict[str, str]:
        done = execute_query(
            decisions=decisions_in(self.store, PACK),
            fs=LocalFS(), codec=WikiCodec(), store=self.store, clock=SystemClock(), pack=PACK, evidence_adapters={}, kb_dir=str(self.folder),
            dump_dir=str(self.folder), check_store_fresh=False, question=question,
        )
        self.assertTrue(done.ok, done.errors)
        return done.called

    def test_the_word_beside_the_word_of_its_kind_or_alone_calls_every_table_of_that_name(self) -> None:
        both = {"table.shop/order": "order", "table.crm/order": "order"}  # written as the question writes it
        for question in ("order 테이블에 누가 써?", "order 테이블", "order", "Order", "who writes to the order table?"):
            with self.subTest(question):
                self.assertEqual(self.called(question), both)

    def test_the_word_in_a_sentence_calls_no_table(self) -> None:
        for question in ("in order to open the shop", "please order it", "order it for the table by the door"):
            with self.subTest(question):
                self.assertEqual(self.called(question), {})


if __name__ == "__main__":
    unittest.main()
