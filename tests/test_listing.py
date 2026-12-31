"""A filter works without a question, in pages: every row is shown once, and what nobody recorded is counted."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import json  # noqa: E402
import shlex  # noqa: E402

import tests  # noqa: E402, F401 - settings of its own
import test_leads  # noqa: E402
import test_search_filters as shared  # noqa: E402
from asking import decisions_in  # noqa: E402
from gungye_wiki.adapters.clock import SystemClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.application.query_uc import NOTHING, QueryOutcome, execute_query  # noqa: E402
from gungye_wiki.domain.filters import FilterError, read_page, read_where  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from scripts import answer, query  # noqa: E402
from test_leads import small_kb  # noqa: E402
from test_search_filters import WORK, decision, work  # noqa: E402


def many() -> Rows:
    """45 rows, five for each size from 0 to 5, and 15 without one."""
    rows = small_kb([(f"rule.n{i:02d}", f"gizmo {i}", "gizmo") for i in range(45)] + [("rule.other", "gizmo", "gizmo")])
    for i in range(45):
        work(rows, f"rule.n{i:02d}", **({"size": i % 6} if i < 30 else {}))
    return rows


class ListingTest(unittest.TestCase):
    def setUp(self) -> None:
        test_leads.LeadsTest.setUp(self)

    def index(self, rows: Rows) -> SqliteStore:
        store = SqliteStore(str(self.folder / "index.sqlite"))
        store.rebuild(rows, WORK, "x", discard=True)
        return store

    def ask(self, store: SqliteStore, text: str = "", given: dict | None = None, **page: object) -> QueryOutcome:
        where = read_where(WORK, **({"types": "option"} if given is None else given))
        wanted = {"sort": None, "desc": False, "limit": None, "after": None, **page}
        return execute_query(
            decisions=decisions_in(store, WORK),
            fs=LocalFS(), codec=WikiCodec(), store=store, clock=SystemClock(), pack=WORK, evidence_adapters={}, kb_dir=str(self.folder),
            dump_dir=str(self.folder), check_store_fresh=False, question=text or None, where=where, page=read_page(WORK, where, **wanted) if page else None,
        )

    def pages(self, store: SqliteStore, text: str = "", **page: object) -> list[list[str]]:
        out, after = [], None
        while True:
            done = self.ask(store, text, after=after, **page)
            self.assertTrue(done.ok, done.errors)
            out.append([n["id"] for n in done.bundle["s1"]["items"]])
            after = done.filtered[0].next
            if not after or len(out) > 9:
                return out

    def test_pages_show_each_row_once_with_equal_and_with_missing_values(self) -> None:
        rows = many()
        store = self.index(rows)
        size = {n["id"]: json.loads(n["attrs_json"]).get("size") for n in rows.table("node")}
        for text in ("", "gizmo"):
            for page in ({}, {"sort": "size"}, {"sort": "size", "desc": True}):
                with self.subTest(text=text, **page):
                    got = self.pages(store, text, limit=20, **page)
                    self.assertEqual([len(p) for p in got], [20, 20, 5])
                    line = sum(got, [])
                    self.assertEqual(sorted(line), [f"rule.n{i:02d}" for i in range(45)])
                    if page:
                        known = sorted((i for i in line if size[i] is not None), key=lambda i: (size[i] * (-1 if page.get("desc") else 1), i))
                        self.assertEqual(line, known + sorted(i for i in line if size[i] is None))
                    elif not text:
                        self.assertEqual(line, sorted(line))

    def test_a_sorted_search_goes_on_behind_its_first_200_hits(self) -> None:
        rows = small_kb([(f"rule.n{i:03d}", "gizmo", "gizmo") for i in range(250)])
        for i in range(250):
            work(rows, f"rule.n{i:03d}", size=250 - i)
        got = self.pages(self.index(rows), "gizmo", sort="size", limit=90)
        self.assertEqual(sum(got, []), [f"rule.n{i:03d}" for i in reversed(range(250))])

    def test_what_nobody_recorded_is_counted_and_listed_on_request(self) -> None:
        store = self.index(many())
        done = self.ask(store, given={"conditions": ("size >= 4",)})
        self.assertEqual((done.filtered[0].matched, done.filtered[0].unknown), (10, {"size": 15}))
        self.assertIn("15 row(s) have no size: left out, --include-unknown lists them", done.rendered_text)
        done = self.ask(store, given={"conditions": ("size >= 4",), "include_unknown": True}, limit=30)
        items = done.bundle["s1"]["items"]
        self.assertEqual((done.filtered[0].matched, len(items), sum(n["unknown"] == ["size"] for n in items)), (25, 25, 15))
        self.assertIn("[not recorded: size]", done.rendered_text)
        # a row of another type has no such field: it is not unknown, it is something else
        self.assertNotIn("rule.other", {n["id"] for n in items})

    def test_the_state_of_a_decision_can_be_unknown_too(self) -> None:
        rows = small_kb([("rule.a", "gizmo", ""), ("rule.b", "gizmo", "")])
        decision(rows, "rule.a", "open")
        rows.upsert("node", {**rows.get("node", ("rule.b",)), "type": "decision", "attrs_json": "{}"})
        done = self.ask(self.index(rows), given={"conditions": ("state = open",)})
        self.assertEqual([n["id"] for n in done.bundle["s1"]["items"]], ["rule.a"])
        self.assertEqual(done.filtered[0].unknown, {"state": 1})

    def test_nothing_that_matches_is_said_as_that(self) -> None:
        done = self.ask(self.index(many()), given={"conditions": ("size > 99",)})
        self.assertEqual((done.ok, done.result, done.near), (True, NOTHING, []))
        self.assertIn("RESULT nothing: no row matches the filter", done.rendered_text)

    def test_mistakes(self) -> None:
        where = read_where(WORK, types="option")
        for page, message in (
            ({"sort": "sise"}, "cannot sort by 'sise'; there are: rank, created, updated, due, open, size, team"), ({"limit": 0}, "--limit goes from 1 to 200"),
            ({"limit": 201}, "--limit goes from 1 to 200"), ({"desc": True}, "--desc needs --sort"),
        ):
            with self.subTest(page), self.assertRaises(FilterError) as caught:
                read_page(WORK, where, **{"sort": None, "desc": False, "limit": None, "after": None, **page})
            self.assertIn(message, str(caught.exception))
        done = self.ask(self.index(many()), after="rule.gone")
        self.assertEqual(done.exit_code, 2)
        self.assertIn("there is no such row any more", done.errors[0])


class ListingCommandsTest(shared.FilterCommandsTest):
    test_both_commands_filter_and_say_so = test_both_commands_refuse_a_mistake_with_2 = None  # they run in their own file

    def test_both_commands_list_without_a_question_and_page(self) -> None:
        code, out, err = self.run_command(query, "--type", "article", "--limit", "1")
        self.assertEqual(code, 0, err)
        following = next(shlex.split(line.split("--after ")[1])[0] for line in out.splitlines() if "next: --after" in line)
        code, out, err = self.run_command(answer, "--type", "article", "--limit", "1", "--after", following, "--format", "json")
        self.assertEqual(code, 0, err)
        packet = json.loads(out)
        self.assertEqual(len([f for f in packet["facts"] if f["id"].startswith("art.")]), 1)
        self.assertGreater([f["id"] for f in packet["facts"]][0], following)
        self.assertEqual((packet["filter"][0]["conditions"], packet["filter"][0]["matched"] > 1), ("type article", True))

    def test_without_question_and_filter_there_is_nothing_to_do(self) -> None:
        for command in (query, answer):
            code, out, err = self.run_command(command)
            self.assertEqual((code, out), (2, ""))
            self.assertIn("without a question a filter is needed", err)


if __name__ == "__main__":
    unittest.main()
