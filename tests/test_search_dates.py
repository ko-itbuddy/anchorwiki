"""Search by the day a row was written down or last changed, and by dates as people say them."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
import test_leads  # noqa: E402
from asking import decisions_in  # noqa: E402
from kagkit.adapters.clock import FixedClock  # noqa: E402
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from kagkit.application.gateway import init_kb  # noqa: E402
from kagkit.application.removal_uc import delete_rows  # noqa: E402
from kagkit.application.query_uc import QueryOutcome, execute_query  # noqa: E402
from kagkit.domain.asked_dates import days_of  # noqa: E402
from kagkit.domain.filters import FilterError, parse_condition, read_page, read_where  # noqa: E402
from kagkit.domain.logical_form import PlanStep, QueryPlan  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402
from scripts import answer, build, query  # noqa: E402
from scripts._filters import calendar_of  # noqa: E402
from scripts._wiring import make_codec  # noqa: E402
from test_leads import small_kb  # noqa: E402
from test_search_filters import WORK, work  # noqa: E402

THURSDAY = date(2026, 12, 31)
NOW = datetime(2026, 12, 23, 1, 2, tzinfo=timezone.utc)
SEOUL, HAWAII = "+09:00", "-10:00"  # there it is still the 22nd


class DaysTest(unittest.TestCase):
    def test_what_people_write(self) -> None:
        for text, first, last in (
            ("today", "2026-12-31", "2026-12-31"), ("yesterday", "2026-12-30", "2026-12-30"), ("7d", "2026-12-24", "2026-12-24"),
            ("2w", "2026-12-17", "2026-12-17"), ("3m", "2026-09-30", "2026-09-30"), ("1y", "2025-12-31", "2025-12-31"),
            ("2026", "2026-01-01", "2026-12-31"), ("2024-02", "2024-02-01", "2024-02-29"), ("2026-12-01", "2026-12-01", "2026-12-01"),
            ("this-week", "2026-12-28", "2027-01-03"), ("last-week", "2026-12-21", "2026-12-27"), ("this-month", "2026-12-01", "2026-12-31"),
            ("Last-Month", "2026-11-01", "2026-11-30"), ("last-year", "2025-01-01", "2025-12-31"),
        ):
            with self.subTest(text):
                self.assertEqual(days_of(text, THURSDAY), (date.fromisoformat(first), date.fromisoformat(last)))
        self.assertEqual(days_of("1m", date(2024, 3, 31)), (date(2024, 2, 29),) * 2)
        self.assertEqual(days_of("last-month", date(2026, 1, 5)), (date(2025, 12, 1), date(2025, 12, 31)))

    def test_what_is_no_date(self) -> None:
        for text in ("", "soon", "2026-02-30", "2026-13", "9999y", "-3d", "d", "2026-1-1", "last-day"):
            self.assertIsNone(days_of(text, THURSDAY), text)

    def test_a_day_is_that_of_the_zone(self) -> None:
        for zone, since, until in ((SEOUL, "2026-12-15T15:00:00Z", "2026-12-16T15:00:00Z"), (HAWAII, "2026-12-16T10:00:00Z", "2026-12-17T10:00:00Z")):
            where = read_where(WORK, calendar=calendar_of(zone, "", NOW), times={"updated_since": "7d" if zone == SEOUL else "6d", "updated_until": "2026-12-16"})
            self.assertEqual([(c.field, c.op, c.values) for c in where.conditions], [("@updated", ">=", (since,)), ("@updated", "<", (until,))])
        self.assertIn("updated >= 2026-12-16T00:00:00-10:00 (asked 6d)", where.said())

    def test_the_configured_zone_gives_way_to_the_asked_one(self) -> None:
        self.assertEqual(calendar_of(None, HAWAII, NOW).now.day, 22)
        self.assertEqual(calendar_of(SEOUL, HAWAII, NOW).now.day, 23)
        with self.assertRaisesRegex(FilterError, "does not know the time zone 'Nowhere/City'"):
            calendar_of("Nowhere/City", "", NOW)

    def test_a_date_of_the_pack_is_compared_with_the_period(self) -> None:
        calendar = calendar_of(SEOUL, "", NOW)
        for text, op, values in (
            ("due >= last-month", ">=", ("2026-11-01",)), ("due > last-month", ">", ("2026-11-30",)), ("due <= last-month", "<=", ("2026-11-30",)),
            ("due < last-month", "<", ("2026-11-01",)), ("due = last-month", "within", ("2026-11-01", "2026-11-30")), ("due = today", "=", ("2026-12-23",)),
        ):
            with self.subTest(text):
                found = parse_condition(text, WORK, ("option",), calendar)
                self.assertEqual((found.op, found.values), (op, values))
        with self.assertRaisesRegex(FilterError, "more than one day"):
            parse_condition("due != 2026", WORK, ("option",), calendar)
        with self.assertRaisesRegex(FilterError, "due is a date; give .*7d.*'soon' is not"):
            parse_condition("due > soon", WORK, ("option",), calendar)


class SearchDatesTest(unittest.TestCase):
    TIMES = {
        "@created": {f"rule.n{i}": f"2026-12-{10 + i}T00:00:00Z" for i in range(6)},
        "@updated": {f"rule.n{i}": f"2026-12-{20 + i // 2}T00:00:00Z" for i in range(4)},
    }

    def setUp(self) -> None:
        test_leads.LeadsTest.setUp(self)
        self.rows = small_kb([(f"rule.n{i}", f"gizmo {i}", "gizmo") for i in range(6)])
        for i in range(6):
            work(self.rows, f"rule.n{i}", due=f"2026-1{i % 2 + 1}-15")
        self.store = SqliteStore(str(self.folder / "index.sqlite"))
        self.store.rebuild(self.rows, WORK, "x", discard=True, times=self.TIMES)

    def ask(self, text: str = "", codec: str = "sqldump-3", page: dict | None = None, **given: object) -> QueryOutcome:
        times = {k: given.pop(k) for k in list(given) if k.endswith(("_since", "_until"))}
        where = read_where(WORK, calendar=calendar_of("+00:00", "", NOW), times=times, **given)
        wanted = {"sort": None, "desc": False, "limit": None, "after": None, **(page or {})}
        return execute_query(
            decisions=decisions_in(self.store, WORK),
            fs=LocalFS(), codec=make_codec(codec), store=self.store, clock=FixedClock(NOW), pack=WORK, evidence_adapters={}, kb_dir=str(self.folder),
            dump_dir=str(self.folder), check_store_fresh=False, question=text or None, where=where, page=read_page(WORK, where, **wanted) if page else None,
        )

    @staticmethod
    def found(done: QueryOutcome) -> str:
        return "".join(n["id"][-1] for n in done.bundle["s1"]["items"])

    def test_since_and_until_with_a_question_and_without(self) -> None:
        for given, wanted in (
            ({"created_since": "2026-12-14"}, "45"), ({"created_until": "2026-12-11"}, "01"), ({"created_since": "11d", "created_until": "10d"}, "23"),
            ({"updated_since": "2026-12-21"}, "23"), ({"updated_since": "2026-12-21", "conditions": ["due = 2026-11"]}, "2"),
            ({"created_since": "2026-12-14T00:00:00+00:00"}, "45"), ({"created_until": "2026-12-14T00:00:00+00:00"}, "01234"),
        ):
            for text in ("", "gizmo"):
                with self.subTest(text=text, **given):
                    self.assertEqual("".join(sorted(self.found(self.ask(text, **given)))), wanted)

    def test_a_row_without_a_stored_time_is_counted(self) -> None:
        done = self.ask(updated_since="2026-12-01")
        self.assertEqual((sorted(self.found(done)), done.filtered[0].unknown), (list("0123"), {"updated": 2}))
        done = self.ask(updated_since="2026-12-01", include_unknown=True)
        self.assertEqual({n["id"][-1]: n["unknown"] for n in done.bundle["s1"]["items"]}, {**{c: [] for c in "0123"}, "4": ["updated"], "5": ["updated"]})

    def test_a_list_begins_with_what_changed_last_and_pages_lose_nothing(self) -> None:
        self.assertEqual(self.found(self.ask(types="option")), "230145")
        self.assertEqual(self.ask(types="option").filtered[0].order, "updated desc")
        for text in ("", "gizmo"):
            for page, wanted in (({"sort": "updated"}, "230145"), ({"sort": "updated", "asc": True}, "012345"), ({"sort": "created"}, "543210")):
                got, after = "", None
                while after != "":
                    done = self.ask(text, types="option", page={**page, "limit": 2, "after": after})
                    got, after = got + self.found(done), done.filtered[0].next
                with self.subTest(text=text, **page):
                    self.assertEqual(got, wanted)

    def step(self, codec: str = "sqldump-3", **args: object) -> QueryOutcome:
        steps = (PlanStep("Seed", {"types": ["option"]}, "s1"), PlanStep(args.pop("do", "Filter"), {"var": "s1", **args}, "s2"), PlanStep("Output", {"vars": ["s2"]}, "out"))
        return execute_query(
            decisions=decisions_in(self.store, WORK),
            fs=LocalFS(), codec=make_codec(codec), store=self.store, clock=FixedClock(NOW), pack=WORK, evidence_adapters={}, kb_dir=str(self.folder),
            dump_dir=str(self.folder), check_store_fresh=False, question="gizmo", where=read_where(WORK, calendar=calendar_of("+00:00", "", NOW)),
            plan=QueryPlan(question="gizmo", steps=steps))

    def test_a_step_of_a_plan_compares_the_dates_of_a_row(self) -> None:
        for field, op, value, wanted in (
            ("recorded_at", ">=", "2026-12-21", "23"), ("recorded_at", ">", "2026-12-20", "23"), ("recorded_at", "<=", "2026-12-20", "01"), ("recorded_at", "<", "2026-12-21", "01"),
            ("recorded_at", ">=", "2d", "23"), ("first_recorded_at", "<=", "2026-12-11T00:00:00+00:00", "01"), ("first_recorded_at", ">", "2026-12-14T00:00:00+00:00", "5"),
        ):
            with self.subTest(field=field, op=op, value=value):
                done = self.step(field=field, op=op, value=value)
                self.assertTrue(done.ok, done.errors)
                self.assertEqual("".join(sorted(n["id"][-1] for n in done.bundle["s2"]["items"])), wanted)
        self.assertEqual([n["id"][-1] for n in self.step(do="Sort", field="first_recorded_at", desc=True).bundle["s2"]["items"]], list("543210"))
        for args, message in (
            ({"field": "recorded_at", "op": "==", "value": "today"}, "recorded_at is a moment; compare it by"), ({"field": "recorded_at", "op": ">", "value": "soon"}, "give a date"),
            ({"field": "recorded", "op": ">", "value": "7d"}, "no row in hand has the field 'recorded'"), ({"field": "recorded_at", "op": ">", "value": "7d", "codec": "sqldump-2"}, "stores no dates of its rows yet"),
        ):
            with self.subTest(args):
                done = self.step(**args)
                self.assertFalse(done.ok)
                self.assertIn(message, " ".join(done.errors))

    def test_a_kb_without_stored_dates_says_so(self) -> None:
        for more in ({"created_since": "7d"}, {"types": "option", "page": {"sort": "updated"}}):
            done = self.ask(codec="sqldump-2", **more)
            self.assertEqual((done.ok, done.exit_code), (False, 2))
            self.assertRegex(" ".join(done.errors), "stores no dates of its rows yet.*migrate.py --times")
        self.assertEqual(self.found(self.ask(codec="sqldump-2", types="option")), "012345")


class DateCommandsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "kb"
        clock, codec = FixedClock(datetime(2026, 11, 3, tzinfo=timezone.utc)), "sqldump-3"
        init_kb(LocalFS(ROOT), TomlPackLoader(), make_codec(codec), clock, kb_dir=str(self.kb), pack_rel="packs/code-repo",
                pack_abs=str(ROOT / "packs" / "code-repo"), codec_name=codec)
        rows = small_kb([("fn.old", "gizmo", "gizmo old"), ("fn.changed", "gizmo", "gizmo before")])
        for at, summary in ((datetime(2026, 11, 3, tzinfo=timezone.utc), "gizmo before"), (datetime(2026, 12, 20, tzinfo=timezone.utc), "gizmo after")):
            rows.upsert("node", {**rows.get("node", ("fn.changed",)), "summary": summary})
            make_codec(codec, clock=FixedClock(at)).write(str(self.kb / "dumps"), rows)
        self.enterContext(mock.patch("scripts._wiring.SystemClock", lambda: FixedClock(NOW)))
        self.enterContext(mock.patch.dict("os.environ", KAG_CACHE_DIR=str(self.kb.parent / "cache")))
        self.assertEqual(self.run_command(build)[0], 0)

    def run_command(self, command, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = command.main([*args, "--kb", str(self.kb)])
        return code, out.getvalue(), err.getvalue()

    def test_what_a_write_stored_is_found_by_its_day(self) -> None:
        for args, wanted in (
            (("--updated-since", "7d"), ["fn.changed"]), (("--created-since", "7d"), []), (("--updated-until", "last-month"), ["fn.old"]),
            (("gizmo", "--updated-since", "7d", "--tz", "+09:00"), ["fn.changed"]),
        ):
            for _ in range(2):  # checked, then as it was kept
                code, out, err = self.run_command(answer, *args, "--format", "json")
                self.assertEqual(code, 0, err)
                with self.subTest(args):
                    self.assertEqual([f["id"] for f in json.loads(out)["facts"]], wanted)
        out = self.run_command(query, "--updated-since", "7d", "--tz", "+09:00")[1]
        self.assertIn("updated >= 2026-12-16T00:00:00+09:00 (asked 7d); now 2026-12-23T10:02:00+09:00", out)

    def test_deletions_are_a_list_of_their_own(self) -> None:
        codec, pack = make_codec("sqldump-3", clock=FixedClock(datetime(2026, 11, 3, tzinfo=timezone.utc))), TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        dumps = str(self.kb / "dumps")
        rows = codec.read(dumps)
        rows.upsert("node", {**rows.get("node", ("fn.old",)), "id": "fn.gone", "label": "gone gizmo"})
        codec.write(dumps, rows)
        for name, day, why in (("fn.old", 20, "no longer | used\n- fn.fake"), ("fn.gone", 2, "copied twice")):
            at = FixedClock(datetime(2026, 12, day, tzinfo=timezone.utc))
            done = delete_rows(make_codec("sqldump-3", clock=at), dumps, pack, at, [f"node:{name}"], reason=why, apply=True)
            self.assertTrue(done.ok, done.error)
        for args, wanted in (
            (("--deleted",), ["node:fn.old", "node:fn.gone"]), (("--deleted-since", "7d"), ["node:fn.old"]),
            (("--deleted-until", "2026-12-02"), ["node:fn.gone"]), (("--deleted", "--limit", "1"), ["node:fn.old"]),
            (("--deleted", "--after", "node:fn.old"), ["node:fn.gone"]), (("--deleted-since", "today"), []),
        ):
            with self.subTest(args):
                code, out, err = self.run_command(answer, *args, "--format", "json")
                self.assertEqual(code, 0, err)
                self.assertEqual([i["row_key"] for i in json.loads(out)["deleted"]["items"]], wanted)
                self.assertNotIn("fn.changed", out)
        code, out, _ = self.run_command(query, "--deleted-since", "7d", "--tz", "+09:00")
        self.assertEqual((code, len(out.splitlines())), (0, 2), out)  # the line end in the reason made no line
        self.assertIn("deleted >= 2026-12-16T00:00:00+09:00 (asked 7d)", out)
        self.assertIn("node:fn.old: gizmo — 2026-12-20 09:00 +09:00; restorable", out)
        table = self.run_command(answer, "--deleted", "--tz=-10:00")[1]
        self.assertIn("no longer \\| used", table)
        self.assertIn("| 2026-12-19 14:00 -10:00 |", table)
        self.assertIn("--after node:fn.old", self.run_command(query, "--deleted", "--limit", "1")[1])
        self.assertNotIn("fn.old", self.run_command(query, "gizmo")[1])

    def test_what_does_not_go_with_a_list_of_deletions(self) -> None:
        for args, message in (
            (("gizmo", "--deleted"), "not question"), (("--deleted-since", "7d", "--type", "function"), "not --type"),
            (("--deleted", "--sort", "created"), "not --sort"), (("--deleted-since", "soon"), "--deleted-since: give a date"),
            (("--deleted", "--after", "node:no"), "does not hold that row key"), (("--deleted", "--limit", "0"), "--limit goes from 1"),
        ):
            for command in (query, answer):
                with self.subTest(args):
                    code, out, err = self.run_command(command, *args)
                    self.assertEqual((code, out), (2, ""))
                    self.assertIn(message, err)

    def test_a_missing_name_and_a_filter_together(self) -> None:
        code, out, err = self.run_command(answer, "별빛상회 gizmo", "--updated-since", "7d", "--format", "json")
        self.assertEqual(code, 0, err)
        packet = json.loads(out)
        self.assertEqual((packet["missing"], [f["id"] for f in packet["facts"]]), (["별빛상회"], ["fn.changed"]))

    def test_a_mistake_ends_with_2(self) -> None:
        for args, message in ((("--created-since", "soon"), "--created-since: give a date"), (("--updated-until", "2026-12-01T09:00"), "a full time with its zone"), (("--type", "function", "--tz", "Mars"), "time zone 'Mars'")):
            code, out, err = self.run_command(query, *args)
            self.assertEqual((code, out), (2, ""))
            self.assertIn(message, err)


if __name__ == "__main__":
    unittest.main()
