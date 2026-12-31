"""A filter on passages of documents that no row is linked to: never a bare "nothing" while the text is there."""

from __future__ import annotations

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
from scripts import add_source, answer, build, fetch, ingest, init, query  # noqa: E402
import test_leads  # noqa: E402
import test_search_filters as filters_of  # noqa: E402
from asking import decisions_in  # noqa: E402
from gungye_wiki.adapters.clock import SystemClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.application import wiki_reads  # noqa: E402
from gungye_wiki.application.query_uc import QueryOutcome, execute_query  # noqa: E402
from gungye_wiki.domain.filters import Condition, Where, read_where  # noqa: E402
from gungye_wiki.domain.logical_form import PlanStep, QueryPlan  # noqa: E402
from gungye_wiki.domain.source_date import IN_FORCE, SourceDate, unknown  # noqa: E402
from test_peers import run  # noqa: E402

# Every filter that says something about rows only, and one value for it.
OF_ROWS = {
    "--type": ["--type", "article"], "--category": ["--category", "doc"], "--exclude-category": ["--exclude-category", "code"],
    "--confidence": ["--confidence", "heuristic"], "--reviewed": ["--reviewed", "no"],
    "--updated-since": ["--updated-since", "2020-01-01"], "--updated-until": ["--updated-until", "2099-01-01"],  # outside git no date is known
}


class FilteredPassagesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(top / "c"), GUNGYE_WIKI_CACHE_DIR=str(top / "k")))
        big, small = top / "big", top / "small"
        for folder in (big, small):
            folder.mkdir()
        (big / "a.md").write_text("# Big\n\n" + "\n".join(f"## Part {i}\n\nThe alpha deploy number {i} runs.\n" for i in range(40)), encoding="utf-8")
        (small / "b.md").write_text("# Small\n\n## One\n\nThe alpha deploy waits for lunch.\n", encoding="utf-8")
        cls.kb = str(top / "kb")
        for command, *args in (
            (init, "--pack", str(ROOT / "packs/policy-docs")), (add_source, "big", str(big), "--kind", "doc"),
            (add_source, "small", str(small), "--kind", "doc"), (fetch,), (ingest,), (build,),
        ):
            code, out = run(command, *args, "--kb", cls.kb)[:2]
            if code:
                raise AssertionError((command.__name__, code, out))

    def ask(self, *args: str) -> dict:
        code, out = run(answer, *args, "--format", "json", "--kb", self.kb)[:2]
        self.assertEqual(code, 0, out)
        return json.loads(out[out.index("{"):])

    @staticmethod
    def sources(found: dict) -> list[str]:
        return [f["evidence"][0]["source"] for f in found["facts"]]

    def test_a_source_filter_finds_the_passages_of_that_source_whatever_the_limit(self) -> None:
        for limit in ([], ["--limit", "1"], ["--limit", "200"]):
            for name in ("small", "big"):
                with self.subTest(name, limit=limit):
                    found = self.ask("alpha deploy", "--source", name, *limit)
                    self.assertEqual(found["result"], "found")
                    self.assertEqual(set(self.sources(found)), {name})
        self.assertEqual(set(self.sources(self.ask("alpha deploy", "--source", "small,big", "--limit", "200"))), {"small", "big"})
        self.assertEqual(set(self.sources(self.ask("alpha deploy", "--exclude-source", "big"))), {"small"})

    def test_what_the_source_does_not_hold_is_nothing(self) -> None:
        found = self.ask("number", "--source", "small")
        self.assertEqual((found["result"], found["facts"]), ("nothing", []))
        self.assertNotIn("passages", found["filter"][0])

    def test_a_filter_on_rows_alone_says_how_many_passages_it_did_not_judge(self) -> None:
        for name, args in OF_ROWS.items():
            with self.subTest(name):
                found = self.ask("alpha deploy", *args)
                self.assertEqual((found["result"], found["facts"]), ("weak", []))
                self.assertEqual(found["filter"][0]["passages"], 41)
                self.assertTrue(any("41" in line and "문단" in line for line in found["about"]), found["about"])
                code, text = run(query, "alpha deploy", *args, "--kb", self.kb)[:2]
                self.assertEqual(code, 0, text)
                self.assertIn("41 passage(s)", text)
                self.assertIn("RESULT weak: no row matches the filter", text)
                self.assertNotIn("RESULT nothing", text)

    def test_passages_without_a_date_are_said_to_show_with_include_unknown(self) -> None:
        asked = ["alpha deploy", "--source", "small", "--updated-since", "today"]
        self.assertTrue(any("--include-unknown" in line for line in self.ask(*asked)["about"]))
        self.assertIn("add --include-unknown", run(query, *asked, "--kb", self.kb)[1])
        self.assertEqual(self.sources(self.ask(*asked, "--include-unknown")), ["small"])
        for line in self.ask("alpha deploy", "--confidence", "heuristic")["about"]:  # there it would show nothing
            self.assertNotIn("--include-unknown 을", line)

    def test_a_passage_is_judged_by_the_day_it_was_put_in(self) -> None:
        self.assertEqual(self.sources(self.ask("alpha deploy", "--source", "small", "--created-since", "2020-01-01")), ["small"])
        found = self.ask("alpha deploy", "--created-until", "2020-01-01")
        self.assertEqual((found["result"], found["facts"]), ("nothing", []))

    def test_nothing_is_said_when_no_text_matches_or_all_that_matches_was_judged(self) -> None:
        for args in (["zebra", "--confidence", "heuristic"], ["number", "--source", "small"], ["zebra"]):
            with self.subTest(args):
                self.assertEqual(self.ask(*args)["result"], "nothing")

    def test_with_a_source_beside_it_only_its_passages_are_counted(self) -> None:
        self.assertEqual(self.ask("alpha deploy", "--source", "small", "--confidence", "heuristic")["filter"][0]["passages"], 1)

    def test_a_list_without_words_says_that_the_source_has_text(self) -> None:
        found = self.ask("--source", "small")
        self.assertEqual((found["result"], found["filter"][0]["texts"]), ("weak", True))
        self.assertTrue(any("찾을 말" in line for line in found["about"]), found["about"])
        found = self.ask("--updated-since", "2020-01-01")  # outside git: no date is known
        self.assertEqual((found["result"], found["filter"][0]["texts"]), ("weak", True))
        self.assertIn("ask with words to see them", run(query, "--updated-since", "2020-01-01", "--kb", self.kb)[1])

    def test_every_filter_of_the_command_is_tried_here(self) -> None:
        text = run(answer, "--help")[1]
        block = text[text.index("filters:"):]
        known = {*OF_ROWS, "--source", "--exclude-source", "--state", "--in-force", "--group", "--where", "--created-since", "--created-until", "--deleted", "--deleted-since", "--deleted-until", "--group-of", "--tz",
                 "--include-unknown", "--sort", "--desc", "--asc", "--limit", "--after"}
        self.assertEqual({w for line in block.splitlines() for w in line.split()[:1] if w.startswith("--") and not w.endswith(",")} - known, set())


class Dates:
    """Stands for an adapter: the date of each passage by its place."""

    def __init__(self, **of: SourceDate) -> None:
        self.of = of

    def source_dates(self, src: object, cited: list) -> list[SourceDate]:
        return [self.of.get(str(place.data["section"]), unknown()) for place, _ in cited]


class MixedTest(unittest.TestCase):
    """Rows and passages in one KB: passage `linked` belongs to the row, `free` and `other` to none."""

    def setUp(self) -> None:
        test_leads.LeadsTest.setUp(self)

    def ask(self, where: Where, with_row: bool = True, text: str = "gizmo", **dates: SourceDate) -> QueryOutcome:
        rows = test_leads.small_kb([("rule.a", "a gizmo", "gizmo")] if with_row else [])
        for name in ("docs", "more"):
            rows.upsert("source", {"name": name, "kind": "doc", "location": name, "main_branch": None, "settings_json": "{}"})
        for key, source in (("linked", "docs"), ("free", "docs"), ("other", "more")):
            place = json.dumps({"doc_id": f"{key}.md", "section": key})
            rows.upsert("chunk", {"chunk_id": key, "source": source, "locator_json": place, "anchor_json": "{}", "parent_id": None, "text": f"{key} gizmo"})
        if with_row:
            filters_of.decision(rows, "rule.a", "valid")
            rows.upsert("chunk_node", {"chunk_id": "linked", "node_id": "rule.a", "origin": "agent", "confidence": "heuristic"})
        store = SqliteStore(str(self.folder / "index.sqlite"))
        store.rebuild(rows, filters_of.WORK, "x", discard=True)
        adapter = filters_of.WORK.evidence_kinds["doc"].adapter
        plan = QueryPlan(text, (PlanStep("Seed", {}, "s1"), PlanStep("Output", {"vars": ["s1"]}, "o")))
        done = execute_query(
            decisions=decisions_in(store, filters_of.WORK),
            fs=LocalFS(), codec=WikiCodec(), store=store, clock=SystemClock(), pack=filters_of.WORK, evidence_adapters={adapter: Dates(**dates)}, kb_dir=str(self.folder),
            dump_dir=str(self.folder), check_store_fresh=False, plan=plan, where=where,
        )
        self.assertTrue(done.ok, done.errors)
        return done

    @staticmethod
    def seen(done: QueryOutcome) -> tuple[list[str], set[str], int]:
        found = done.bundle["s1"]
        return [n["id"] for n in found["items"]], {c["chunk_id"] for c in found["chunk_hits"]}, done.filtered[0].passages

    def test_what_only_rows_have_leaves_the_passages_out_and_counts_them(self) -> None:
        for given in ({"types": "decision"}, {"confidence": "heuristic"}, {"reviewed": "no"}, {"state": "valid"}, {"in_force": True},
                      {"conditions": ("state = valid",)}, {"conditions": ("size > 1",)}):
            with self.subTest(given):
                where = read_where(filters_of.WORK, **given)
                self.assertFalse(where.fits_passages)
                _, _, left = self.seen(self.ask(where, with_row=False))
                self.assertEqual(left, 3)
                nodes, _, left = self.seen(self.ask(where))
                if given not in ({"in_force": True}, {"conditions": ("size > 1",)}):  # it rests on no evidence here, and is of no size
                    self.assertEqual((nodes, left), (["rule.a"], 2))

    def test_a_group_leaves_the_passages_out_and_counts_them(self) -> None:
        # What `--group` becomes before the search: its name and the rows in it.
        for members, nodes, left in ((frozenset({"rule.a"}), ["rule.a"], 2), (frozenset(), [], 3)):
            with self.subTest(members):
                done = self.ask(Where(group="g", ids=(members,)))
                self.assertEqual(self.seen(done)[::2], (nodes, left))
                self.assertEqual(done.result, "found" if nodes else "weak")

    def test_passages_whose_date_was_judged_and_failed_are_nothing(self) -> None:
        old = dict.fromkeys(("linked", "free", "other"), SourceDate("2026-05-01T09:00:00+09:00"))
        self.assertEqual(self.ask(self.when(">="), False, **old).result, "nothing")
        self.assertEqual(self.ask(self.when(">="), False, **{**old, "free": unknown()}).result, "weak")

    def test_the_source_judges_rows_and_passages_each_by_their_own(self) -> None:
        nodes, passages, left = self.seen(self.ask(read_where(filters_of.WORK, sources="more")))
        self.assertEqual((nodes, passages, left), ([], {"other"}, 0))

    def when(self, op: str, field: str = "@updated", unknown_too: bool = False) -> Where:
        return Where(conditions=(Condition(field, op, ("2026-06-01T00:00:00Z",)),), include_unknown=unknown_too)

    def test_a_date_judges_a_passage_by_when_its_text_changed(self) -> None:
        dates = {"free": SourceDate("2026-07-01T09:00:00+09:00"), "other": SourceDate("2026-05-01T09:00:00+09:00")}
        for with_row in (False, True):
            with self.subTest(with_row=with_row):
                _, passages, left = self.seen(self.ask(self.when(">="), with_row, **dates))
                self.assertEqual((passages & {"free", "other"}, left), ({"free"}, 1))  # `linked` has no date
                _, passages, _ = self.seen(self.ask(self.when("<="), with_row, **dates))
                self.assertEqual(passages & {"free", "other"}, {"other"})

    def test_the_only_one_that_fits_is_found_however_low_it_ranks(self) -> None:
        dates = {"free": SourceDate("2026-07-01T09:00:00+09:00"), "linked": SourceDate("2026-05-01T09:00:00+09:00"), "other": SourceDate("2026-05-01T09:00:00+09:00")}
        with mock.patch.object(wiki_reads, "AT_FIRST", 1):
            for lone in ("linked", "free", "other"):
                late = {key: dates["free"] if key == lone else dates["other"] for key in dates}
                with self.subTest(lone):
                    self.assertEqual(self.seen(self.ask(self.when(">="), False, **late)), ([], {lone}, 0))

    def test_the_day_a_law_comes_into_force_is_no_change(self) -> None:
        law = {"free": SourceDate("2026-07-01", meaning=IN_FORCE)}
        self.assertEqual(self.seen(self.ask(self.when(">="), False, **law)), ([], set(), 3))

    def test_a_passage_without_a_stored_day_is_left_out_and_shown_when_asked(self) -> None:
        dates = {"free": SourceDate("2026-07-01T09:00:00+09:00")}
        self.assertEqual(self.seen(self.ask(self.when(">=", "@created"), False, **dates)), ([], set(), 3))
        done = self.ask(self.when(">=", "@created", unknown_too=True), False, **dates)
        self.assertEqual(self.seen(done), ([], {"linked", "free", "other"}, 0))
        self.assertEqual({tuple(c["unknown"]) for c in done.bundle["s1"]["chunk_hits"]}, {("created",)})


if __name__ == "__main__":
    unittest.main()
