"""A filter is applied before the limit of a search, in every search of a question, and a mistake in it is no empty answer."""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from tests.hosted import accept_places  # noqa: E402
from tests.asking import decisions_in  # noqa: E402
from gungye_wiki.adapters.clock import SystemClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from tests.test_filters import POLICY_FIELDS  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.application.fetch_uc import STAMP_REL  # noqa: E402
from gungye_wiki.application.query_uc import NOTHING, QueryOutcome, execute_query  # noqa: E402
from gungye_wiki.domain.decision import QUOTE_CHANGED, standing  # noqa: E402
from gungye_wiki.domain.filters import FilterError, Page, Where, read_where  # noqa: E402
from gungye_wiki.domain.logical_form import PlanStep, QueryPlan  # noqa: E402
from gungye_wiki.domain.model import PERSON, Rows  # noqa: E402
from gungye_wiki.domain.pack_schema import FieldSpec  # noqa: E402
from gungye_wiki.domain.row_hash import compute_row_sha256  # noqa: E402
from scripts import answer, build, fetch, query  # noqa: E402
from tests.test_leads import PACK, said, small_kb  # noqa: E402

LIBRARY = ROOT / "examples" / "town-library"
FIELDS = {name: FieldSpec(name, kind, required=False) for name, kind in {"size": "int", "due": "date", "open": "bool", "team": "text"}.items()}
WORK = replace(PACK, node_types={**PACK.node_types, "option": replace(PACK.node_types["option"], fields=FIELDS)})


def work(rows: Rows, node: str, **attrs: object) -> None:
    row = rows.get("node", (node,))
    assert row is not None
    rows.upsert("node", {**row, "type": "option", "attrs_json": json.dumps(attrs)})


def decision(rows: Rows, node: str, state: str) -> None:
    row = rows.get("node", (node,))
    assert row is not None
    attrs = {"state": state, "question": "q", "owner": "o", "default": "none"}
    if state == "valid":
        attrs |= {"decided_on": "2026-01-02", "decided_by": "o"}
    rows.upsert("node", {**row, "type": "decision", "attrs_json": json.dumps(attrs)})


def review(rows: Rows, node: str, verdict: str, by: str = "v1") -> None:
    row = rows.get("node", (node,))
    assert row is not None
    rows.upsert("review", {
        "row_key": f"node:{node}", "round": 1, "verdict": verdict, "row_sha256": compute_row_sha256("node", row, []), "reason": "r",
        "reviewer_checklist_version": by, "reviewed_at": "2026-01-01T00:00:00+00:00",
    })


def docs(rows: Rows) -> None:
    rows.upsert("source", {"name": "docs", "kind": "doc", "location": "docs", "main_branch": None, "settings_json": "{}"})


class SearchFiltersTest(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        stamp = self.folder / STAMP_REL
        stamp.parent.mkdir()
        stamp.write_text(json.dumps({"docs": SystemClock().now().isoformat()}), encoding="utf-8")

    def ask(self, rows: Rows, where: Where, text: str = "gizmo", plan: QueryPlan | None = None, page: Page | None = None) -> QueryOutcome:
        store = SqliteStore(str(self.folder / "index.sqlite"))
        store.rebuild(rows, WORK, "x", discard=True)
        return execute_query(
            decisions=decisions_in(store, WORK),
            fs=LocalFS(), codec=WikiCodec(), store=store, clock=SystemClock(), pack=WORK, evidence_adapters={}, kb_dir=str(self.folder),
            dump_dir=str(self.folder), check_store_fresh=False, question=text, plan=plan, where=where, page=page,
        )

    def ids(self, rows: Rows, **given: Any) -> str:
        done = self.ask(rows, read_where(WORK, **given))
        self.assertTrue(done.ok, done.errors)
        return "".join(sorted(n["id"][-1] for n in done.bundle["s1"]["items"]))

    def test_a_match_below_the_first_200_is_found(self) -> None:
        worse = "with many other words that make it a worse match " * 4
        rows = small_kb([(f"rule.n{i:03d}", "gizmo", "gizmo gizmo") for i in range(400)] + [("rule.z", "a gizmo", worse)])
        work(rows, "rule.z", size=7)
        self.assertEqual(self.ids(rows, conditions=("size = 7",)), "z")
        self.assertEqual(self.ids(rows, types="option"), "z")
        # what was possible before: the best hits first, then the filter
        plan = QueryPlan("gizmo", (
            PlanStep("Seed", {"limit": 200}, "s"), PlanStep("Filter", {"var": "s", "field": "type", "op": "==", "value": "option"}, "f"),
            PlanStep("Output", {"vars": ["f"]}, "o"),
        ))
        self.assertEqual(self.ask(rows, Where(), plan=plan).bundle["f"]["items"], [])

    def test_a_passage_is_found_for_the_rows_that_match(self) -> None:
        rows = small_kb([(f"rule.n{i:03d}", "other", "thing") for i in range(60)])
        docs(rows)
        for i in range(60):
            text = "gizmo" if i < 59 else "gizmo " + "and a long text around it " * 8
            place = json.dumps({"doc_id": "d.md", "section": f"s{i}"})
            rows.upsert("chunk", {"chunk_id": f"c{i:02d}", "source": "docs", "locator_json": place, "anchor_json": "{}", "parent_id": None, "text": text})
            rows.upsert("chunk_node", {"chunk_id": f"c{i:02d}", "node_id": f"rule.n{i:03d}", "origin": "agent", "confidence": "heuristic"})
        work(rows, "rule.n059", team="ops")
        done = self.ask(rows, read_where(WORK, conditions=("team = ops",)))
        self.assertEqual([n["id"] for n in done.bundle["s1"]["items"]], ["rule.n059"])
        self.assertEqual([c["chunk_id"] for c in done.bundle["s1"]["chunk_hits"]], ["c59"])

    def test_each_option_alone_and_two_together(self) -> None:
        rows = small_kb([(f"rule.{i}", f"gizmo {i}", "gizmo") for i in "abcdef"])
        work(rows, "rule.a", size=9, due="2026-01-31", open=True, team="Ops East")
        work(rows, "rule.b", size=10, due="2026-02-01", open=False, team="sales")
        work(rows, "rule.c")
        row = rows.get("node", ("rule.d",))
        assert row is not None
        rows.upsert("node", {**row, "confidence": "confirmed"})
        for node, verdict, by in (("a", "pass", "v1"), ("b", "pass", PERSON), ("c", "unresolved", "v1")):
            review(rows, f"rule.{node}", verdict, by)
        docs(rows)
        rows.upsert("evidence", {"row_key": "node:rule.e", "seq": 1, "kind": "doc", "source": "docs", "locator_json": "{}", "anchor_json": "{}"})
        for given, wanted in (
            ({}, "abcdef"), ({"types": "option"}, "abc"), ({"types": "function, option"}, "abcdef"), ({"sources": "docs"}, "e"),
            ({"confidence": "confirmed"}, "d"), ({"confidence": "confirmed,heuristic"}, "abcdef"),
            ({"reviewed": "no"}, "def"), ({"reviewed": "pass"}, "ab"), ({"reviewed": "person"}, "b"), ({"reviewed": "unresolved,no"}, "cdef"),
            ({"conditions": ("size > 9",)}, "b"), ({"conditions": ("size in 9,11",)}, "a"), ({"conditions": ("size != 9",)}, "b"),
            ({"conditions": ("open = false",)}, "b"), ({"conditions": ("team ~ EAST",)}, "a"),
            ({"conditions": ("due >= 2026-02-01",)}, "b"), ({"conditions": ("due < 2026-02-01",)}, "a"),
            ({"types": "option", "reviewed": "pass"}, "ab"), ({"conditions": ("size >= 9", "size < 10")}, "a"),
            ({"types": "function", "conditions": ("path = x.py",)}, "def"), ({"types": "function", "reviewed": "pass"}, ""),
        ):
            with self.subTest(given):
                self.assertEqual(self.ids(rows, **given), wanted)

    def test_a_state_is_the_one_that_was_worked_out(self) -> None:
        rows = small_kb([(f"rule.{i}", f"gizmo {i}", "gizmo") for i in "abcd"])
        for node, state in (("a", "valid"), ("b", "valid"), ("c", "open")):
            decision(rows, f"rule.{node}", state)
        rows.upsert("edge", {"src": "rule.b", "rel": "replaces", "dst": "rule.a", "origin": "agent", "confidence": "heuristic"})
        for given, wanted in (
            ({"state": "valid"}, "b"), ({"state": "open,valid"}, "bc"), ({"conditions": ("state = valid",)}, "b"),
            ({"in_force": True}, "b"), ({"state": "replaced"}, "a"),  # and the one in force does not come along
        ):
            with self.subTest(given):
                self.assertEqual(self.ids(rows, **given), wanted)

    def test_a_valid_decision_whose_quote_changed_is_not_in_force(self) -> None:
        rows = small_kb([("rule.a", "gizmo", "gizmo"), ("rule.b", "gizmo", "gizmo")])
        for node in ("rule.a", "rule.b"):
            decision(rows, node, "valid")
        store = SqliteStore(str(self.folder / "index.sqlite"))
        store.rebuild(rows, WORK, "x")
        stands = standing(rows, WORK, changed={"node:rule.a": QUOTE_CHANGED})
        for given, wanted in (({"state": "valid"}, ["rule.a", "rule.b"]), ({"in_force": True}, ["rule.b"])):
            done = execute_query(
                fs=LocalFS(), codec=WikiCodec(), store=store, clock=SystemClock(), pack=WORK, evidence_adapters={}, kb_dir=str(self.folder),
                dump_dir=str(self.folder), check_store_fresh=False, question="gizmo", where=read_where(WORK, **given), decisions=stands,
            )
            self.assertEqual(sorted(n["id"] for n in done.bundle["s1"]["items"]), wanted)

    def test_unreviewed_everyday_words_lead_only_to_rows_that_match(self) -> None:
        rows = small_kb([("rule.a", "alpha", "x"), ("rule.b", "beta", "y")], filler=20)
        for node in ("rule.a", "rule.b"):
            said(rows, node, "sprocket")
        work(rows, "rule.b", size=1)
        self.assertEqual([n["id"] for n in self.ask(rows, Where(), "sprocket").leads], ["rule.a", "rule.b"])
        self.assertEqual([n["id"] for n in self.ask(rows, read_where(WORK, conditions=("size = 1",)), "sprocket").leads], ["rule.b"])

    def test_the_answer_says_what_was_filtered(self) -> None:
        rows = small_kb([("rule.a", "gizmo", "gizmo"), ("rule.b", "gizmo", "gizmo")])
        work(rows, "rule.a", size=3)
        shown = self.ask(rows, read_where(WORK, types="option", conditions=("size > 1",))).rendered_text
        self.assertIn("filter: type option; size > 1 (rows matched: 1)", shown)
        self.assertNotIn("filter:", self.ask(rows, Where()).rendered_text)
        none = self.ask(rows, read_where(WORK, conditions=("size > 9",)))
        self.assertEqual((none.result, [(f.said, f.matched) for f in none.filtered]), (NOTHING, [("size > 9", 0)]))

    def test_a_plan_can_say_it_in_its_search(self) -> None:
        rows = small_kb([(f"rule.{i}", "gizmo", "gizmo") for i in "ab"])
        work(rows, "rule.a", size=3)

        def plan(where: object) -> QueryOutcome:
            steps = (PlanStep("Seed", {"where": where}, "s"), PlanStep("Output", {"vars": ["s"]}, "o"))
            return self.ask(rows, Where(), plan=QueryPlan("gizmo", steps))

        self.assertEqual([n["id"] for n in plan(["size = 3"]).bundle["s"]["items"]], ["rule.a"])
        for wrong, message in ((["sise = 3"], "unknown field 'sise'"), ("size = 3", "a list of conditions")):
            done = plan(wrong)
            self.assertEqual((done.ok, done.exit_code), (False, 2))
            self.assertIn(message, done.errors[0])

    def test_a_filter_holds_for_a_search_after_a_filter_step(self) -> None:
        rows = small_kb([(f"rule.{i}", "gizmo", "gizmo") for i in "ab"])
        work(rows, "rule.a", size=3)
        steps = (PlanStep("Seed", {}, "s"), PlanStep("Filter", {"var": "s", "field": "size", "op": "==", "value": 9}, "f"), PlanStep("Seed", {}, "t"),
                 PlanStep("Output", {"vars": ["t"]}, "o"))
        done = self.ask(rows, read_where(WORK, types="option"), plan=QueryPlan("gizmo", steps))
        self.assertEqual([n["id"] for n in done.bundle["t"]["items"]], ["rule.a"])

    def test_mistakes_name_what_is_allowed(self) -> None:
        for given, message in (
            ({"types": "optoin"}, "unknown type 'optoin'; there are: binding, "), ({"types": ","}, "unknown type ','"),
            ({"confidence": "sure"}, "unknown confidence 'sure'; there are: heuristic, tool-checked, confirmed"),
            ({"reviewed": "yes"}, "there are: no, pass, person, refuted, unresolved"), ({"state": "closed"}, "there are: open, valid, replaced"),
            ({"types": "function", "state": "open"}, "a state belongs to decisions"),
            ({"types": "function", "conditions": ("size = 1",)}, "unknown field 'size'; there are: language, path, signature, symbol"),
        ):
            with self.subTest(given), self.assertRaises(FilterError) as caught:
                read_where(WORK, **given)
            self.assertIn(message, str(caught.exception))
        done = self.ask(small_kb([("rule.a", "gizmo", "")]), read_where(WORK, sources="docs"))
        self.assertEqual((done.exit_code, done.errors), (2, ["unknown source 'docs'; there are: none"]))

    def test_text_output_honors_limit_and_reports_omitted_rows(self) -> None:
        from gungye_wiki.application.query_text import ResultText

        many = [(f"rule.r{i:02d}", f"item {i}", "") for i in range(23)]
        rows = small_kb(many)
        done = self.ask(rows, read_where(WORK, types="function"), text="", page=Page(by="id", limit=100))
        self.assertEqual(done.exit_code, 0)
        self.assertIn("[s1] 23 node(s)", done.rendered_text)
        bullets = [line for line in done.rendered_text.splitlines() if line.startswith("  - ")]
        self.assertEqual(len(bullets), 23, done.rendered_text)

        # When max_rows caps output at 20, the omitted count is stated explicitly.
        wiki = type("_W", (), {
            "decisions": {}, "evidence_of": lambda self, _id: [], "citation": lambda self, _ev: "",
            "adapter_of_source": lambda self, _s: "", "clock": type("_C", (), {"now": lambda self: None})(),
        })()
        items = [{"id": f"rule.r{i:02d}", "type": "policy_rule", "label": f"item {i}", "confidence": "heuristic"} for i in range(23)]
        lines = ResultText(wiki, {}, False, {}, max_rows=20).step("s1", {"kind": "nodes", "items": items})  # type: ignore[arg-type]
        self.assertEqual(sum(line.startswith("  - ") for line in lines), 20)
        self.assertIn("3 more row(s) not shown (--limit 23 or --json shows all)", "\n".join(lines))


class FilterCommandsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())) / "town-library"
        shutil.copytree(LIBRARY, self.home, ignore=shutil.ignore_patterns("kb.db*", ".state"))
        self.kb = self.home / "kb"
        accept_places(self, self.kb, self.home)
        for command in (fetch, build):
            self.assertEqual(self.run_command(command)[0], 0)

    def run_command(self, command, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = command.main([*args, "--kb", str(self.kb)])
        return code, out.getvalue(), err.getvalue()

    def test_both_commands_filter_and_say_so(self) -> None:
        asked = ("이용규칙", "--type", "regulation", "--where", "effective_from >= 2025-01-01")
        code, out, err = self.run_command(query, *asked)
        self.assertEqual(code, 0, err)
        self.assertIn("filter: type regulation; effective_from >= 2025-01-01 (rows matched: 1)", out)
        code, out, err = self.run_command(answer, *asked)
        self.assertEqual(code, 0, err)
        self.assertIn("거른 조건: type regulation; effective_from >= 2025-01-01 (기록된 행 1건, 문서 문단 0건)", out)

    def test_both_commands_refuse_a_mistake_with_2(self) -> None:
        for command in (query, answer):
            for args, message in (
                (("--where", "since > 1"), f"unknown field 'since'; there are: {POLICY_FIELDS}"),
                (("--source", "x"), "unknown source 'x'; there are: "), (("--state", "open"), "this pack has none"), (("--in-force",), "this pack has none"),
            ):
                with self.subTest(command=command.__name__, args=args):
                    code, out, err = self.run_command(command, "이용규칙", *args)
                    self.assertEqual((code, out), (2, ""))
                    self.assertIn(message, err)


if __name__ == "__main__":
    unittest.main()
