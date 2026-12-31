"""Calculated groups in a KB: how they get in and out, and that nobody takes them for a fact."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.grouper.child import ChildRun  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.application.gateway import apply_gateway_changes, init_kb, record_row  # noqa: E402
from gungye_wiki.application.group_uc import clear_groups, run_grouping  # noqa: E402
from gungye_wiki.application.misread import drop_misread  # noqa: E402
from gungye_wiki.application.removal_uc import delete_rows, restore_rows  # noqa: E402
from gungye_wiki.application.review_uc import add_review_verdict, count_review_items, promote_row  # noqa: E402
from gungye_wiki.domain import checks  # noqa: E402
from gungye_wiki.domain.answer_schema import validate_ai_response_against_packet  # noqa: E402
from gungye_wiki.domain.grouping import Group, GroupingFailed, UnknownGrouper, grouping_input, look  # noqa: E402
from gungye_wiki.domain.model import canonical_json, Change  # noqa: E402
from gungye_wiki.domain.node_id import new_id, place_of, source_of  # noqa: E402
from gungye_wiki.domain.redaction import Refusal  # noqa: E402
from scripts import answer as answer_cli  # noqa: E402
from scripts import check as check_cli  # noqa: E402
from scripts import build as build_cli  # noqa: E402
from scripts import delete as delete_cli  # noqa: E402
from scripts import group as group_cli  # noqa: E402
from scripts import query as query_cli  # noqa: E402
from scripts import restore as restore_cli  # noqa: E402
from scripts import review as review_cli  # noqa: E402
from scripts import words as words_cli  # noqa: E402
from tests.test_map_write import ANY_FN, CART_FN, CART_ID, ONE, MapCase  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
CLOCK = FixedClock(datetime(2026, 12, 23, tzinfo=timezone.utc))
A, B, C, D = (f"fn.app/{p}.py::{n}" for p, n in (("orders", "read"), ("orders", "write"), ("users", "check"), ("users", "drop")))
GUESS = "fn.app/guess.py::maybe"
ORDERS = "cluster.by-file/orders.py"
STATE = "grouping.by-file/"


def node(node_id: str, kind: str = "function", grade: str = "tool-checked", **attrs: str) -> Change:
    name = node_id.rpartition("::")[2]
    if kind == "function":
        place = place_of(node_id)
        assert place is not None, node_id
        attrs = {"path": place[2], "symbol": name}
    row = {"id": node_id, "type": kind, "label": name, "summary": "", "attrs_json": canonical_json(attrs), "origin": "extract", "confidence": grade}
    return Change("upsert", "node", row)


def edge(src: str, dst: str, rel: str = "calls", grade: str = "tool-checked") -> Change:
    return Change("upsert", "edge", {"src": src, "rel": rel, "dst": dst, "origin": "extract", "confidence": grade})


def by_file(nodes, edges, seed=0):
    files: dict[str, list[str]] = {}
    for n in nodes:
        files.setdefault(place_of(n.id)[2], []).append(n.id)
    return "by-file", "1", [Group(path, path, tuple(ids)) for path, ids in files.items()]


class GroupCase(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = Path(self.enterContext(tempfile.TemporaryDirectory())) / "kb"
        self.dumps = str(self.kb / "dumps")
        self.codec = WikiCodec(clock=CLOCK)
        pack = "packs/code-repo"
        init_kb(LocalFS(ROOT), TomlPackLoader(), self.codec, CLOCK, kb_dir=str(self.kb), pack_rel=pack, pack_abs=str(ROOT / pack))
        self.name_it("by-file")
        self.tool(*(node(i) for i in (A, B, C, D)), edge(A, B), edge(C, D))

    def name_it(self, name: str) -> None:
        path = self.kb / "kb.toml"
        lines = [x for x in path.read_text(encoding="utf-8").splitlines() if not x.startswith("grouper")]
        path.write_text("\n".join([f'grouper = "{name}"', *lines]) + "\n", encoding="utf-8")

    def rows(self):
        return self.codec.read(self.dumps)

    def tool(self, *changes: Change) -> None:
        rows, done = apply_gateway_changes(self.rows(), list(changes), PACK, faults_of, by_tool=True)
        self.assertTrue(done.ok, done.error)
        self.assertEqual(self.codec.write(self.dumps, rows), ())

    def refute(self, key: str) -> None:
        code, said = self.cli(review_cli, "add", "--row-key", key, "--verdict", "refuted", "--reason", "it is something else")
        self.assertEqual(code, 0, said)

    def group(self, run=by_file, name: str = "by-file", **more):
        return run_grouping(self.codec, self.dumps, PACK, faults_of, name, run, **more)

    def files(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in Path(self.dumps).iterdir() if p.is_file()}

    def look(self, name: str = "by-file"):
        return look(self.rows(), PACK, name)

    def cli(self, cli, *args: str) -> tuple[int, str]:
        said = StringIO()
        with redirect_stdout(said), redirect_stderr(said):
            try:
                code = cli.main([*args, "--kb", str(self.kb)])
            except SystemExit as stop:
                code = int(stop.code or 0)
        return code, said.getvalue()


class TestTheRun(GroupCase):
    def test_it_stores_groups_members_and_what_they_were_made_from(self) -> None:
        done = self.group()
        self.assertTrue(done.ok, done.error)
        self.assertEqual((done.groups, done.members, done.written), (2, 4, True))
        self.assertEqual({e["dst"] for e in self.rows().table("edge") if e["src"] == ORDERS}, {A, B})
        state = json.loads(self.rows().get("node", (STATE,))["attrs_json"])
        self.assertEqual((state["grouper"], state["version"], state["groups"], state["members"]), ("by-file", "1", 2, 4))
        self.assertTrue(self.look().current)

    def test_a_second_run_writes_nothing(self) -> None:
        self.group()
        before = self.files()
        done = self.group()
        self.assertEqual((done.ok, done.written, self.files()), (True, False, before))

    def test_a_refused_row_refuses_the_whole_result(self) -> None:
        before = self.files()
        refusal = Refusal("node", ORDERS, "dumps", "label", "token")
        with mock.patch.object(self.codec, "screen", side_effect=lambda rows, stored, by_hand=(): (rows, (refusal,))):
            done = self.group()
        self.assertFalse(done.ok)
        self.assertIn(ORDERS, done.error)
        self.assertEqual(self.files(), before)

    def test_dry_run_writes_nothing(self) -> None:
        before = self.files()
        done = self.group(dry_run=True)
        self.assertEqual((done.ok, done.added, self.files()), (True, 7, before))

    def test_only_checked_rows_go_in(self) -> None:
        self.tool(node(GUESS, grade="heuristic"), edge(A, GUESS, grade="heuristic"), edge(A, C, grade="heuristic"))
        nodes, edges = grouping_input(self.rows(), PACK)
        self.assertEqual({n.id for n in nodes}, {A, B, C, D})
        self.assertEqual({(e.src, e.dst) for e in edges}, {(A, B), (C, D)})

    def test_a_function_that_nobody_checked_goes_in_with_a_checked_relation(self) -> None:
        """`extract.py` stores the functions of Python before a map is drawn, and the map leaves their grade."""
        self.tool(node(GUESS, grade="heuristic"), edge(A, GUESS))
        rows = self.rows()
        for grade in ("tool-checked", "confirmed"):
            with self.subTest(grade):
                rows.get("edge", (A, "calls", GUESS))["confidence"] = grade
                nodes, edges = grouping_input(rows, PACK)
                self.assertEqual({n.id for n in nodes}, {A, B, C, D, GUESS})
                self.assertIn((A, GUESS), {(e.src, e.dst) for e in edges})
        self.assertTrue(self.group().ok)
        self.assertEqual(self.rows().get("node", (GUESS,))["confidence"], "heuristic")

    def test_a_refuted_function_stays_out_although_a_checked_relation_names_it(self) -> None:
        self.tool(node(GUESS, grade="heuristic"), edge(A, GUESS))
        self.refute(f"node:{GUESS}")
        nodes, edges = grouping_input(self.rows(), PACK)
        self.assertEqual({n.id for n in nodes}, {A, B, C, D})
        self.assertNotIn(GUESS, {end for e in edges for end in (e.src, e.dst)})

    def test_a_refuted_relation_brings_nothing_in(self) -> None:
        self.tool(node(GUESS, grade="heuristic"), edge(A, GUESS))
        self.refute(f"edge:{A}|calls|{GUESS}")
        self.assertEqual({n.id for n in grouping_input(self.rows(), PACK)[0]}, {A, B, C, D})

    def test_a_deleted_function_or_relation_brings_nothing_in(self) -> None:
        for key in (f"node:{GUESS}", f"edge:{A}|calls|{GUESS}"):
            with self.subTest(key):
                self.tool(node(GUESS, grade="heuristic"), edge(A, GUESS))
                self.assertIn(GUESS, {n.id for n in grouping_input(self.rows(), PACK)[0]})
                code, said = self.cli(delete_cli, key, "--reason", "entered twice", "--apply")
                self.assertEqual(code, 0, said)
                self.assertNotIn(GUESS, {n.id for n in grouping_input(self.rows(), PACK)[0]})
                self.assertEqual(self.cli(restore_cli, key, "--apply")[0], 0)

    def test_its_own_group_does_not_keep_a_function_in(self) -> None:
        """The relation of a group to its member is written as tool-checked too."""
        call = edge(A, GUESS)
        self.tool(node(GUESS, grade="heuristic"), call)
        self.group()
        self.assertIn(GUESS, {e["dst"] for e in self.rows().table("edge") if e["rel"] == "groups"})
        self.tool(Change("delete", "edge", call.row))
        self.assertNotIn(GUESS, {n.id for n in grouping_input(self.rows(), PACK)[0]})
        self.assertTrue(self.look().old)

    def test_why_there_was_nothing_to_group(self) -> None:
        self.name_it("by-calls")
        self.tool(*(Change("delete", "edge", edge(*ends).row) for ends in ((A, B), (C, D))), *(node(i, grade="heuristic") for i in (A, B, C, D)))
        said = self.cli(group_cli)[1]
        self.assertIn("nothing to group", said)
        self.assertIn("map.py draws", said)
        index = {"analyzers": "python_ast@1", "commit": "1" * 40, "coverage": "calls=full", "source": "app", "tree": "2" * 40}
        self.tool(node("idx.app/", "source_index", **index))  # of `extract.py`
        self.assertIn("map.py draws", self.cli(group_cli)[1])
        self.tool(node("idx.app/", "source_index", **index, inputs="calls=1 map=2"))
        said = self.cli(group_cli)[1]
        self.assertIn("nothing to group", said)
        self.assertNotIn("map.py", said)

    def test_groups_are_no_part_of_the_next_input(self) -> None:
        before = grouping_input(self.rows(), PACK)
        self.group()
        self.assertEqual(grouping_input(self.rows(), PACK), before)

    def test_a_group_that_is_gone_takes_its_rows(self) -> None:
        self.group()
        self.tool(Change("delete", "edge", edge(C, D).row), node(C, grade="heuristic"), node(D, grade="heuristic"))
        self.assertFalse(self.look().current)
        self.assertEqual(self.group().removed, 3)
        self.assertIsNone(self.rows().get("node", ("cluster.by-file/users.py",)))
        self.assertTrue(self.look().current)

    def test_a_result_that_breaks_the_contract_writes_nothing(self) -> None:
        self.group()
        before = self.files()
        calls: list[int] = []

        def unsteady(nodes, edges, seed=0):
            calls.append(seed)
            return "by-file", "1", [Group("k", "k", (A if len(calls) % 2 else B,))]

        for said, run in {
            "not given": lambda n, e, seed=0: ("by-file", "1", [Group("k", "k", ("fn.no/where",))]),
            "no version": lambda n, e, seed=0: ("by-file", " ", []),
            "calls itself": lambda n, e, seed=0: ("other", "1", []),
            "order": unsteady,
        }.items():
            with self.subTest(said):
                done = self.group(run)
                self.assertFalse(done.ok)
                self.assertIn(said, done.error)
                self.assertEqual(self.files(), before)

    def test_rows_that_changed_meanwhile_stop_the_write(self) -> None:
        def slow(nodes, edges, seed=0):
            if seed == 0:
                self.tool(node("fn.app/new.py::new"))
            return by_file(nodes, edges)

        done = self.group(slow)
        self.assertFalse(done.ok)
        self.assertIn("changed", done.error)
        self.assertFalse(self.look().stored)

    def test_another_algorithm_replaces_the_result(self) -> None:
        self.group()
        done = self.group(lambda n, e, seed=0: ("all", "1", [Group("one", "one", tuple(x.id for x in n))]), "all")
        self.assertTrue(done.ok, done.error)
        self.assertEqual({n["id"] for n in self.rows().table("node") if n["type"] in ("cluster", "grouping")}, {"cluster.all/one", "grouping.all/"})

    def test_a_new_name_for_the_same_members_is_told(self) -> None:
        self.group()

        def renamed(nodes, edges, seed=0):
            return "by-file", "2", [Group(f"x{name}", label, ids) for name, label, ids in by_file(nodes, edges)[2]]

        self.assertEqual(self.group(renamed).renamed, (("orders.py", "xorders.py"), ("users.py", "xusers.py")))

    def test_clear_takes_all_of_it(self) -> None:
        before = self.rows()
        self.group()
        self.assertEqual(clear_groups(self.codec, self.dumps, PACK, faults_of).removed, 7)
        self.assertEqual({t: self.rows().table(t) for t in ("node", "edge")}, {t: before.table(t) for t in ("node", "edge")})


class TestItIsNoFact(GroupCase):
    def setUp(self) -> None:
        super().setUp()
        self.waiting = count_review_items(self.rows())  # the words that the pack brings
        self.group()

    def test_no_answer_and_no_search_holds_a_group(self) -> None:
        self.assertEqual(self.cli(build_cli)[0], 0)

        def plan(*steps: dict) -> str:
            shown = [s["out"] for s in steps]
            path = self.kb.parent / f"plan{len(list(self.kb.parent.iterdir()))}.json"
            path.write_text(json.dumps({"question": "read", "steps": [*steps, {"op": "Output", "args": {"vars": shown}, "out": "o"}]}), encoding="utf-8")
            return str(path)

        read = {"op": "Seed", "args": {"text": "read"}, "out": "a"}
        asked = {
            "its name": ["orders.py"],
            "a member": ["read"],
            "its type": ["--type", "cluster"],
            "the state": ["--type", "grouping"],
            "a plan with its type": ["--plan", plan({"op": "Seed", "args": {"text": "orders.py", "types": ["cluster"]}, "out": "a"})],
            "a plan along the relation": ["--plan", plan(read, {"op": "Expand", "args": {"var": "a", "rel": "groups"}, "out": "b"})],
            "a path over it": ["--plan", plan({"op": "Path", "args": {"a": A, "b": C}, "out": "a"})],
        }
        self.tool(edge(ORDERS, C, "groups"))  # now a path from A to C leads over the group, and over nothing else
        self.assertEqual(self.cli(build_cli)[0], 0)
        for cli in (answer_cli, query_cli):
            for what, args in asked.items():
                with self.subTest(cli=cli.__name__, what=what):
                    code, said = self.cli(cli, *args)
                    self.assertEqual(code, 0, said)
                    for word in ("cluster.by-file", "grouping.by-file", "-[groups]", "|groups|", '"groups"'):
                        self.assertNotIn(word, said)
        self.assertIn(A, self.cli(answer_cli, "read")[1])

    def test_a_reply_that_cites_one_is_refused(self) -> None:
        code, said = self.cli(answer_cli, "read", "--format", "json")
        self.assertEqual(code, 0, said)
        packet = json.loads(said[said.index("{"):])
        for badge in ("tool-checked", "heuristic:미확인", "confirmed:model"):
            with self.subTest(badge):
                reply = f"| `[{badge}]` | `{ORDERS}` | `app@git:abcdef1` | orders.py:1 |"
                ok, errors = validate_ai_response_against_packet(reply, packet)
                self.assertFalse(ok)
                self.assertIn(ORDERS, " ".join(errors))

    def test_nobody_reviews_or_raises_one(self) -> None:
        self.assertEqual(count_review_items(self.rows()), self.waiting)
        before = self.files()
        for key in (f"node:{ORDERS}", f"edge:{ORDERS}|groups|{A}", f"node:{STATE}"):
            with self.subTest(key):
                verdict = add_review_verdict(self.codec, CLOCK, self.dumps, PACK, faults_of, row_key=key, verdict="pass", reason="looks right", by_person=True)
                raised = promote_row(self.codec, self.dumps, PACK, faults_of, key)
                for done in (verdict, raised):
                    self.assertFalse(done.ok)
                    self.assertIn("calculated", done.error)
        self.assertEqual(self.files(), before)

    def test_no_hand_writes_one_or_hangs_something_on_it(self) -> None:
        before = self.files()
        mine = {"grouper": "by-file", "key": "mine"}
        for table, row in {
            "node": {**node("cluster.by-file/mine", "cluster", "heuristic", **mine).row, "origin": "agent"},
            "edge": {**edge(ORDERS, C, "groups", "heuristic").row, "origin": "agent"},
            "evidence": {"row_key": f"node:{ORDERS}", "seq": 1, "kind": "code", "source": "app", "locator_json": "{}", "anchor_json": "{}"},
            "node_concept": {"node_id": ORDERS, "concept": "orders", "evidence": "", "confidence": "heuristic"},
        }.items():
            with self.subTest(table):
                done = record_row(self.codec, self.dumps, PACK, faults_of, table, row)
                self.assertFalse(done.ok)
                self.assertIn("calculated", done.error)
        self.assertEqual(self.files(), before)

    def test_a_group_gets_no_everyday_words(self) -> None:
        before = self.files()
        for row in (ORDERS, STATE):
            code, said = self.cli(words_cli, "--row", row, "--add", "주문 일")
            self.assertEqual(code, 1, said)
            self.assertIn("calculated", said)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.cli(words_cli, "--row", A, "--add", "주문 읽기")[0], 0)

    def test_delete_leaves_groups_to_the_tool(self) -> None:
        done = delete_rows(self.codec, self.dumps, PACK, CLOCK, [f"node:{ORDERS}"], reason="no", apply=True)
        self.assertFalse(done.ok)
        self.assertIn("group.py --clear", done.error)

    def test_a_member_that_is_deleted_and_comes_back(self) -> None:
        self.assertTrue(delete_rows(self.codec, self.dumps, PACK, CLOCK, [f"node:{B}"], reason="gone", apply=True).ok)
        self.assertEqual((self.look().current, self.look().broken), (False, ()))
        back = restore_rows(self.codec, self.dumps, PACK, CLOCK, [f"node:{B}"], faults_of, apply=True)
        self.assertTrue(back.ok, back.error)
        self.assertIn(f"edge:{ORDERS}|groups|{B}", back.behind)
        self.assertEqual((self.look().current, self.look().broken), (False, ()))
        self.assertEqual(count_review_items(self.rows()), self.waiting + 2)  # the function and its call, as after any restore

    def test_a_function_whose_code_is_gone_is_not_held_by_its_group(self) -> None:
        self.tool(Change("delete", "edge", edge(A, B).row), Change("delete", "node", node(B).row))
        self.assertIsNone(self.rows().get("edge", (ORDERS, "groups", B)))
        self.assertEqual((self.look().current, self.look().broken), (False, ()))

    def test_a_row_read_from_the_wrong_file_goes_although_it_is_grouped(self) -> None:
        place = {"locator_json": '{"path":"orders.py"}', "anchor_json": '{"commit":"c","blob_sha":"b"}'}
        rows = self.rows()
        rows.set_table("edge", [e for e in rows.table("edge") if e["rel"] == "groups"])
        rows.set_table("evidence", [{"row_key": f"node:{B}", "seq": 1, "kind": "code", "source": "app", **place}])
        vcs = mock.Mock(**{"is_misread.return_value": True})
        source = mock.Mock()
        source.name = "app"
        self.assertEqual(drop_misread(rows, vcs, [source], set(), PACK), [f"node:{B}"])
        self.assertIsNone(rows.get("edge", (ORDERS, "groups", B)))


def all_in_one(nodes, edges, seed=0):
    return "one", "1", [Group("all", "all", tuple(n.id for n in nodes))]


class TestTheMapBesideGroups(MapCase):
    def test_a_group_keeps_nothing_that_the_map_no_longer_finds(self) -> None:
        self.draw()
        self.assertTrue(run_grouping(self.codec, self.dumps, PACK, faults_of, "one", all_in_one).ok)
        self.assertIsNotNone(self.rows().get("edge", ("cluster.one/all", "groups", CART_FN)))
        done = self.draw(routes=(ONE,), gaps=())
        self.assertTrue({f"node:{CART_ID}", f"node:{CART_FN}", f"node:{ANY_FN}"} <= set(done.deleted), done)
        self.assertEqual(done.lowered, ())
        self.assertIsNone(self.rows().get("edge", ("cluster.one/all", "groups", CART_FN)))
        found = look(self.rows(), PACK, "one")
        self.assertEqual((found.broken, bool(found.old)), ((), True))


    def test_a_reviewed_row_that_is_gone_is_lowered_although_it_is_grouped(self) -> None:
        self.draw()
        self.approve(f"node:{CART_ID}")
        self.assertTrue(run_grouping(self.codec, self.dumps, PACK, faults_of, "one", all_in_one).ok)
        self.assertIsNotNone(self.rows().get("edge", ("cluster.one/all", "groups", CART_ID)))
        self.assertIn(f"node:{CART_ID}", self.draw(routes=(ONE,), gaps=()).lowered)
        self.assertEqual(self.rows().get("node", (CART_ID,))["confidence"], "heuristic")


class TestTheMerge(GroupCase):
    def test_a_member_in_two_groups_that_no_run_made(self) -> None:
        self.group()
        self.tool(edge(ORDERS, C, "groups"))
        self.assertIn("no run", " ".join(self.look().broken))
        self.assertTrue(self.group().ok)
        self.assertEqual(self.look().broken, ())

    def test_groups_without_a_state_and_of_another_algorithm(self) -> None:
        self.group()
        self.assertIn("by-table", " ".join(self.look("by-table").broken))
        self.tool(Change("delete", "node", self.rows().get("node", (STATE,))))
        self.assertTrue(self.look().broken)

    def test_nothing_named_and_nothing_stored(self) -> None:
        found = self.look("none")
        self.assertEqual((found.stored, found.broken, found.old), (False, (), ()))


class TestTheNotice(GroupCase):
    def notice(self, *args: str) -> str:
        """The line of C21; the exit code has to agree with it."""
        self.assertEqual(self.cli(build_cli)[0], 0)
        code, said = self.cli(check_cli, *args)
        line = next(x for x in said.splitlines() if "C21_groups" in x)
        if line.startswith("FAIL"):
            self.assertEqual(code, 1, said)
        return line

    def test_nothing_to_look_at_passes(self) -> None:
        self.assertTrue(self.notice().startswith("WARN C21_groups"))  # an algorithm is named and has not run
        self.name_it("none")
        self.assertTrue(self.notice("--gate", "merge").startswith("ok C21_groups"))

    def test_a_current_result_passes_and_breaks_no_other_check(self) -> None:
        def lines() -> dict[str, str]:
            self.assertEqual(self.cli(build_cli)[0], 0)
            found = (x.split(" ", 2) for x in self.cli(check_cli)[1].splitlines() if x.startswith(("ok C", "WARN C", "FAIL C")))
            return {name: verdict for verdict, name, *_ in found}

        before = lines()
        self.assertTrue(self.group().ok)
        self.assertEqual(lines(), {**before, "C21_groups": "ok"})
        self.assertIn("2 group(s), 4 member(s)", self.notice("--gate", "merge"))

    def test_an_old_result_warns_and_stops_a_merge(self) -> None:
        self.group()
        self.tool(edge(A, D))
        self.assertTrue(self.notice().startswith("WARN C21_groups"))
        line = self.notice("--gate", "merge")
        self.assertTrue(line.startswith("FAIL C21_groups"), line)
        self.assertIn("scripts/group.py", line)

    def test_a_result_that_no_run_gave_fails(self) -> None:
        self.group()
        self.tool(edge(ORDERS, C, "groups"))
        self.assertTrue(self.notice().startswith("FAIL C21_groups"))
        self.group()
        self.name_it("none")
        line = self.notice()
        self.assertTrue(line.startswith("FAIL C21_groups"), line)
        self.assertIn("scripts/group.py --clear removes them", line)
        self.assertNotIn("anew", line)  # with "none" there is nothing to calculate

    def test_two_branches_that_both_ran_meet_in_one_line(self) -> None:
        names = ("node.sql", "node_grouping.sql")  # the item of the state, and what a run notes on it

        def after(*changes: Change) -> dict[str, Path]:
            self.tool(*changes)
            self.assertTrue(self.group().ok)
            copies = {name: self.kb.parent / f"{len(list(self.kb.parent.iterdir()))}-{name}" for name in names}
            for name, copy in copies.items():
                shutil.copy(Path(self.dumps) / name, copy)
            return copies

        base = after()
        first = "fn.app/orders.py::a"  # places where no line of the other branch is next to it
        ours = after(node(first))
        self.tool(Change("delete", "node", self.rows().get("node", (first,))))
        theirs = after(node("fn.app/users.py::a"))
        merged = {}
        for name in names:
            done = subprocess.run(["git", "merge-file", "-p", str(ours[name]), str(base[name]), str(theirs[name])], capture_output=True, text=True, encoding="utf-8")
            merged[name] = done.stdout
        state = next(line for line in ours["node.sql"].read_text(encoding="utf-8").splitlines() if STATE in line).rsplit("'", 2)[1]  # its number
        # sqldump-6 stores detail_sha on node.sql, so changing node_grouping.sql conflicts in node.sql too.
        self.assertEqual({name: text.count("<<<<<<<") for name, text in merged.items()}, {"node.sql": 1, "node_grouping.sql": 1}, merged)
        conflict = merged["node_grouping.sql"].partition("<<<<<<<")[2].partition(">>>>>>>")[0]
        self.assertIn(state, conflict)


SLEEPS = "import time\ntime.sleep(60)\n"
CRASHES = "import os\nos._exit(9)\n"
SAYS = "raise RuntimeError('no such matrix')\n"
WRONG = "import json, sys\nopen(sys.argv[4], 'w').write(json.dumps({'name': 'by-file', 'version': '1', 'groups': [['k', 1, []]]}))\n"
SCRIPT = ROOT / "scripts" / "group.py"


class TestTheChild(GroupCase):
    def script(self, text: str) -> Path:
        path = self.kb / "child.py"
        path.write_text(text, encoding="utf-8")
        return path

    def test_what_goes_wrong_in_the_algorithm_ends_only_the_child(self) -> None:
        before = self.files()
        for said, text, limit in (("0.5 s", SLEEPS, 0.5), ("exit 9", CRASHES, 30), ("no such matrix", SAYS, 30)):
            with self.subTest(said):
                done = self.group(ChildRun(self.script(text), "by-file", limit))
                self.assertFalse(done.ok)
                self.assertIn(said, done.error)
                self.assertEqual(self.files(), before)

    def test_the_real_child_runs_a_name_of_the_list(self) -> None:
        run = ChildRun(SCRIPT, "none", 60)
        self.assertEqual(run(*grouping_input(self.rows(), PACK), 0), ("none", "1", []))
        with self.assertRaisesRegex(UnknownGrouper, "os:system"):
            ChildRun(SCRIPT, "os:system", 60)([], [], 0)

    def test_an_answer_that_is_none(self) -> None:
        with self.assertRaises(GroupingFailed):
            ChildRun(self.script(WRONG), "by-file", 30)([], [], 0)


class TestTheCommand(GroupCase):
    def test_an_unknown_name_stops_only_this_command(self) -> None:
        self.group()
        self.name_it("mine")
        self.assertEqual(self.cli(build_cli)[0], 0)
        code, said = self.cli(answer_cli, "read")
        self.assertEqual(code, 0, said)
        before = self.files()
        code, said = self.cli(group_cli)
        self.assertEqual((code, self.files()), (2, before), said)
        self.assertIn("'mine'", said)
        code, said = self.cli(group_cli, "--status")
        self.assertEqual(code, 0, said)
        self.assertIn("cannot be calculated on this computer", said)

    def test_none_removes_nothing(self) -> None:
        self.group()
        self.name_it("none")
        before = self.files()
        code, said = self.cli(group_cli)
        self.assertEqual((code, self.files()), (0, before), said)
        self.assertIn("--clear", said)

    def test_status_says_whether_it_is_current(self) -> None:
        self.assertIn("nothing is stored", self.cli(group_cli, "--status")[1])
        self.group()
        code, said = self.cli(group_cli, "--status", "--json")
        found = json.loads(said)
        self.assertEqual((code, found["stored"], found["current"], found["groups"], found["members"]), (0, True, True, 2, 4))
        self.assertTrue(found["calculated_at"].startswith("2026-12-23"))
        self.tool(node("fn.app/new.py::new"))
        found = json.loads(self.cli(group_cli, "--status", "--json")[1])
        self.assertFalse(found["current"])
        self.assertTrue(found["why"])

    def test_clear_and_its_preview(self) -> None:
        self.group()
        before = self.files()
        self.assertEqual(self.cli(group_cli, "--clear", "--dry-run")[0], 0)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.cli(group_cli, "--clear")[0], 0)
        self.assertFalse(self.look().stored)

    def words_on_a_group(self) -> None:
        """As `words.py` wrote them while it took a group for a row; a review has looked at one."""
        self.group()
        grade, told = {"evidence": "", "confidence": "heuristic"}, []
        for row, word in ((ORDERS, "주문 일"), (A, "주문 읽기")):
            told += [Change("upsert", "concept", {"key": f"say.{row}", "phrase": "orders", "confidence": "heuristic"}),
                     Change("upsert", "node_concept", {"node_id": row, "concept": f"say.{row}", **grade}),
                     Change("upsert", "term", {"term": word, "concept": f"say.{row}", "origin": "agent", **grade})]
        self.tool(*told)
        self.assertTrue(add_review_verdict(
            self.codec, CLOCK, self.dumps, PACK, faults_of, row_key=f"term:주문 일|say.{ORDERS}", verdict="refuted", reason="no").ok)

    def left(self) -> tuple[set[str], int]:
        return {t["term"] for t in self.rows().table("term") if t["concept"].startswith("say.")}, len(self.rows().table("review"))

    def test_words_on_a_current_group_do_not_warn(self) -> None:
        self.words_on_a_group()
        found = checks.groups(self.rows(), PACK, "by-file", True)
        self.assertEqual((found.ok, found.warning), (True, False))

    def test_membership_drift_warns_about_words_until_regrouped(self) -> None:
        self.words_on_a_group()
        self.assertTrue(delete_rows(self.codec, self.dumps, PACK, CLOCK, [f"node:{B}"], reason="gone", apply=True).ok)
        found = checks.groups(self.rows(), PACK, "by-file", False)
        self.assertEqual((found.ok, found.warning), (True, True))
        self.assertIn("re-check 1 search word(s)", found.detail)
        done = self.group()
        self.assertTrue(done.ok, done.error)
        self.assertEqual(done.words, (f"주문 일 ({ORDERS})",))
        self.assertFalse(checks.groups(self.rows(), PACK, "by-file", True).warning)

    def test_orphan_group_words_warn_and_clear(self) -> None:
        concept = f"say.{ORDERS}"
        self.tool(Change("upsert", "concept", {"key": concept, "phrase": "orders", "confidence": "heuristic"}),
                  Change("upsert", "term", {"term": "주문 일", "concept": concept, "evidence": "",
                                            "origin": "agent", "confidence": "heuristic"}))
        found = checks.groups(self.rows(), PACK, "none", False)
        self.assertEqual((found.ok, found.warning), (True, True))
        self.assertIn("search words refer to 1 missing group(s)", found.detail)
        self.assertEqual(clear_groups(self.codec, self.dumps, PACK, faults_of).words, (f"주문 일 ({ORDERS})",))
        self.assertFalse(checks.groups(self.rows(), PACK, "none", False).warning)

    def test_clear_takes_out_the_words_that_stand_on_a_group(self) -> None:
        self.words_on_a_group()
        said = StringIO()
        with redirect_stdout(said):
            code = group_cli._tell("", clear_groups(self.codec, self.dumps, PACK, faults_of), False, False)
        self.assertEqual(code, 0)
        self.assertIn("re-check 1 search word(s) from changed or removed groups", said.getvalue())
        self.assertIn(f"주문 일 ({ORDERS})", said.getvalue())
        self.assertEqual(self.left(), ({"주문 읽기"}, 0))

    def test_the_preview_names_the_words_and_leaves_them(self) -> None:
        self.words_on_a_group()
        before = self.files()
        done = clear_groups(self.codec, self.dumps, PACK, faults_of, dry_run=True)
        self.assertEqual((done.words, done.written, self.files()), ((f"주문 일 ({ORDERS})",), False, before))

    def takes_them_out(self, run) -> None:
        self.words_on_a_group()
        done = self.group(run)
        self.assertTrue(done.ok, done.error)
        self.assertEqual((done.words, done.written), ((f"주문 일 ({ORDERS})",), True))
        self.assertEqual(self.left(), ({"주문 읽기"}, 0))

    def test_a_run_preserves_the_words_and_reviews_of_an_unchanged_group(self) -> None:
        self.words_on_a_group()
        before = self.files()
        done = self.group()
        self.assertTrue(done.ok, done.error)
        self.assertEqual((done.words, done.written, self.files()), ((), False, before))

    def test_a_run_takes_out_the_words_of_a_group_that_goes(self) -> None:
        self.takes_them_out(lambda nodes, edges, seed=0: ("by-file", "1", [Group("all", "all", (A, B, C, D))]))

    def test_wrong_use(self) -> None:
        for args in (["--status", "--clear"], ["--timeout", "0"], ["--timeout", "soon"]):
            with self.subTest(args):
                self.assertEqual(self.cli(group_cli, *args)[0], 2)

    def pack_with(self, old: str, new: str):
        other = self.kb / "pack"
        shutil.copytree(ROOT / "packs" / "code-repo", other)
        types = other / "types.toml"
        text = types.read_text(encoding="utf-8")
        self.assertIn(old, text)
        types.write_text(text.replace(old, new, 1), encoding="utf-8")
        return TomlPackLoader().load(str(other))

    def test_a_pack_without_a_place_for_groups(self) -> None:
        done = run_grouping(self.codec, self.dumps, self.pack_with("[types.grouping]", "[types.other]"), faults_of, "by-file", by_file)
        self.assertFalse(done.ok)
        self.assertIn("grouping", done.error)

    def test_a_hand_made_type_of_that_name_stays_a_fact(self) -> None:
        fields = 'fields = { grouper = "text", key = "text" }\n'
        self.pack_with(fields + 'writer = "tool-only"', fields)
        kinds = self.kb / "pack" / "evidence.toml"  # a kind of evidence that the hand-made type may cite
        kinds.write_text(kinds.read_text(encoding="utf-8").replace('node_types = ["module",', 'node_types = ["cluster", "module",', 1), encoding="utf-8")
        pack = TomlPackLoader().load(str(self.kb / "pack"))
        row = {**node("cluster.prod", "cluster", "heuristic", grouper="x", key="prod").row, "origin": "agent"}
        rows = self.codec.read(self.dumps)
        rows.upsert("source", {"name": "app", "kind": "code", "location": "../app", "main_branch": "main", "settings_json": "{}"})
        self.codec.write(self.dumps, rows)
        line = {"kind": "code", "source": "app", "locator_json": {"path": "a.py", "line": 1, "line_end": 1},
                "anchor_json": {"commit": "0" * 40, "sha256": "0" * 64}}
        done = record_row(WikiCodec(clock=CLOCK, pack=pack), self.dumps, pack, faults_of, "node", row, [line])
        self.assertTrue(done.ok, done.error)

    def test_by_table_from_the_setting_to_the_stored_groups(self) -> None:
        table, unread = "table.db/shop/orders", "table.db/shop/old"
        self.tool(
            *(node(t, "table", database="db", schema="shop") for t in (table, unread)),
            node("bind.app/db%3Adefault", "binding", client=source_of(A), base="db:default", server="db"),
            edge(A, table, "reads"), edge(C, table, "writes"), edge(D, table, "reads", "heuristic"))
        self.name_it("by-table")
        code, said = self.cli(group_cli)
        self.assertEqual(code, 0, said)
        self.assertIn("by-table@1: 1 group(s), 3 member(s)", said)
        held = {(e["src"], e["dst"]) for e in self.rows().table("edge") if e["rel"] == "groups"}
        cluster = new_id("cluster", "by-table", table)
        self.assertEqual(held, {(cluster, m) for m in (table, A, C)})  # a guess puts nobody into a group
        self.assertEqual(self.rows().get("node", (cluster,))["label"], self.rows().get("node", (table,))["label"])
        self.assertEqual(self.cli(build_cli)[0], 0)
        self.assertIn("ok C21_groups by-table@1", self.cli(check_cli)[1])
        self.assertIn("nothing to change", self.cli(group_cli)[1])

    def test_the_child_of_the_command_is_this_script(self) -> None:
        with mock.patch.object(group_cli, "ChildRun", side_effect=lambda script, name, limit: by_file) as made:
            code, said = self.cli(group_cli, "--timeout", "7", "--json")
        self.assertEqual(code, 0, said)
        self.assertEqual(made.call_args.args, (Path(group_cli.__file__).resolve(), "by-file", 7.0))
        self.assertEqual(json.loads(said)["groups"], 2)


if __name__ == "__main__":
    unittest.main()
