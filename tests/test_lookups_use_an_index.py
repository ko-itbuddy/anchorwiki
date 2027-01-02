"""Every lookup that answers a question goes through an index: no table that grows with the wiki is read whole."""

from __future__ import annotations

import io
import json
import random
import re
import shutil
import sqlite3
import sys
import tempfile
import traceback
import unittest
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from hosted import accept_places  # noqa: E402
from gungye_wiki.adapters.ddl.check_query import check_query  # noqa: E402
from gungye_wiki.adapters.store.built_tables import FINDING_TABLES  # noqa: E402
from gungye_wiki.adapters.store.rows import Writing, make_tables  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.application import view_uc  # noqa: E402
from gungye_wiki.application.ask_value_uc import AskedValues, values_asked, writers_in  # noqa: E402
from gungye_wiki.application.breaks_uc import breaks_of  # noqa: E402
from gungye_wiki.application.query_uc import path_between  # noqa: E402
from gungye_wiki.domain.found_rows import shortest_path  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from scripts import answer, build, ddl, fetch, query  # noqa: E402
from scripts._filters import NodesByKey  # noqa: E402
from tests import test_steps_of_a_value as value_steps  # noqa: E402
from tests.old_form import git  # noqa: E402

LIBRARY = ROOT / "examples" / "town-library"
# As large as the pack and its settings, however much is written down. `dump_file` has one row for each SQL file, never for an item, and
# whether the database holds what the files say needs every one of them: by their names it would be the same rows and a count that is a scan too.
SMALL = frozenset({"dump_file", "meta", "source", "node_type", "rel_type", "sqlite_master", "sqlite_schema", "schema_migration", "cache_entry"})  # the cache has a limit
RELATION = {"question": "이용규칙", "steps": [
    {"op": "Seed", "args": {"text": "이용규칙"}, "out": "s"},
    {"op": "Expand", "args": {"var": "s", "dir": "both", "depth": 2}, "out": "g"},
    {"op": "Output", "args": {"vars": ["g"]}, "out": "o"},
]}
ASKED = {
    "words": ("대출 기간",),
    "words of a passage": ("연체하면 어떻게 되나요",),
    "a word that is written wrong": ("이용규직 연채료",),
    "a name in one piece": ("이용규칙.md 연체료",),
    "date": ("이용규칙", "--updated-since", "2020-01-01"),
    "day a passage was put in": ("연체하면 어떻게 되나요", "--created-since", "2020-01-01", "--include-unknown"),
    "date without words": ("--created-since", "2020-01-01", "--sort", "created"),
    "attribute": ("이용규칙", "--where", "effective_from >= 2025-01-01"),
    "attribute without words": ("--where", "effective_from >= 2025-01-01", "--sort", "effective_from"),
    "type": ("이용규칙", "--type", "regulation"),
    "grade": ("이용규칙", "--confidence", "heuristic"),
    "grade without words": ("--confidence", "confirmed,heuristic"),
    "not reviewed": ("이용규칙", "--reviewed", "no"),
    "not reviewed without words": ("--reviewed", "no,refuted"),
}
# Who asks > method of the store: the tables read whole on purpose, because the answer is about all of them.
ON_PURPOSE = {
    # A reading in parts divides the whole wiki among several readers, so it has to know every passage and every row:
    # it says how many there are of all, and how many changed.
    "parts_uc.py collect > load_all": {"chunk", "node"},
}
# The same for faults. This may only get shorter: what is gone has to leave it.
KNOWN: dict[str, set[str]] = {}

_NAMED = re.compile(r'\b(?:FROM|JOIN)\s+"?(\w+)"?(?:\s+(?:AS\s+)?(?!(?:WHERE|JOIN|ON|LEFT|ORDER|GROUP|LIMIT|UNION|INNER)\b)"?(\w+)"?)?', re.I)


def of_store(frame: traceback.FrameSummary) -> bool:
    return "adapters/store/" in Path(frame.filename).as_posix()


def whole_reads(conn: sqlite3.Connection, sql: str) -> list[str]:
    """The tables, and search tables, that this statement reads from the first row to the last."""
    named: dict[str, list[str]] = {}
    views = dict(conn.execute("SELECT name, sql FROM sqlite_schema WHERE type = 'view'"))
    for table, alias in _NAMED.findall(sql):
        named.setdefault(alias or table, []).append(table)  # two parts of a statement may use one alias for two tables
        for inner, short in _NAMED.findall(views.get(table, "")):  # the plan names the tables inside a view: the view is meant
            named.setdefault(short or inner, []).append(inner if inner in SMALL else table)
    # An index with a condition holds those rows alone, as the passages without a text: reading all of it is no whole read.
    partial = {name for name, made in conn.execute("SELECT name, sql FROM sqlite_schema WHERE type = 'index'") if " WHERE " in (made or "").upper()}
    found = []
    for (_, _, _, step) in conn.execute("EXPLAIN QUERY PLAN " + sql):
        if not (scan := re.match(r"SCAN (\w+)(.*)", step)):
            continue
        if "VIRTUAL TABLE" in scan[2] and not re.search(r"INDEX \d+:$", scan[2]):
            continue  # a search with MATCH, or a list that was handed over
        if scan[2].rpartition(" INDEX ")[2] in partial:
            continue
        for name in named.get(scan[1], [scan[1]]):
            if name not in SMALL and name not in ("CONSTANT", "json_each") and name not in found:
                found.append(name)
    return found


class Watch:
    """Collects the whole reads of every connection that is opened meanwhile, with who asked for them."""

    def __init__(self) -> None:
        self.found: dict[tuple[str, str], str] = {}
        self.statements = 0

    @contextmanager
    def on(self) -> Iterator[None]:
        real = sqlite3.connect

        def connect(path: str, *args: object, **more: object) -> sqlite3.Connection:
            conn = real(path, *args, **more)
            conn.set_trace_callback(lambda sql: self._look(real, path, bool(more.get("uri")), sql))
            return conn

        with mock.patch.object(sqlite3, "connect", connect):
            yield

    def _look(self, real, path: str, uri: bool, sql: str) -> None:
        if not re.match(r"\s*(SELECT|WITH)\b", sql, re.I) or re.search(r"FROM 'main'\.'\w+_config'$", sql):
            return  # the second is what a search table asks itself
        stack = [f for f in reversed(traceback.extract_stack())  # a .venv may lie inside the project: a library is nobody who asks
                 if Path(f.filename).parent.is_relative_to(ROOT) and "site-packages" not in f.filename and Path(f.filename) != Path(__file__)]
        if any(f.name == "rebuild" for f in stack):
            return  # writes the database; answers nothing yet
        self.statements += 1
        in_store = [f.name for f in stack if of_store(f) and Path(f.filename).name != "opened.py"  # it hands on the queries of the methods
                    and f.name.isidentifier() and not f.name.startswith("_")]
        caller = next((f for f in stack if not of_store(f)), None)
        who = f"{Path(caller.filename).name} {caller.name}" if caller else "?"
        try:
            conn = real(path, uri=uri)  # a file that is opened by its address is explained by its address
            try:
                if path == ":memory:":  # the copy of the findings: another connection does not see it
                    make_tables(Writing(conn), FINDING_TABLES)
                tables = whole_reads(conn, sql)
            finally:
                conn.close()
        except Exception as error:  # sqlite3 swallows what is raised in here, and the statement would pass unseen
            tables = [f"not explained ({error})"]
        for table in tables:
            self.found.setdefault((table, f"{who} > {in_store[0] if in_store else '?'}"), " ".join(sql.split())[:300])


class OfAnExample(unittest.TestCase):
    example = LIBRARY

    def setUp(self) -> None:
        home = Path(self.enterContext(tempfile.TemporaryDirectory())) / self.example.name
        shutil.copytree(self.example, home, ignore=shutil.ignore_patterns("kb.db*", ".state"))
        if (home / "code").is_dir():  # code is read from a repository
            for told in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-q", "-m", "example")):
                git(home, *told)
        self.kb = home / "kb"
        accept_places(self, self.kb, home)
        for command, *more in ((fetch,), (build,)):
            code, said = self.run_command(command, *more)
            self.assertEqual(code, 0, said)

    def run_command(self, command, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = command.main([*args, "--kb", str(self.kb)])
        return code, out.getvalue()


class WhatBreaksTest(OfAnExample):
    example = ROOT / "examples" / "shop"

    def test_the_walk_to_the_last_step_reads_no_table_whole(self) -> None:
        self.assertEqual(self.run_command(query, "쿠폰")[0], 0)  # makes the two views from all rows
        found, watch = [], Watch()

        def kept(*given: Any, **more: Any) -> Any:
            found.append(breaks_of(*given, **more))
            return found[-1]

        with mock.patch.object(view_uc, "breaks_of", kept), watch.on():
            code, said = self.run_command(query, "get_coupon_discount 지우면 어디가 깨져?")
        self.assertEqual((code, len(found)), (0, 1), said)
        self.assertEqual([(end.id.partition("::")[2], end.steps) for end in found[0].ends], [("request_refund", 3)])
        self.assertIn("calls", {link.rel for link in found[0].links})
        self.assertFalse(found[0].looked_everywhere)  # map.py has not read this example
        self.assertEqual(watch.found, {})

        with self.subTest("the tables that a function reaches"), watch.on():
            self.assertEqual(self.run_command(ddl, "--touched-by", "request_refund"), (0, "no table was found\n"))
            self.assertEqual(self.run_command(ddl, "--touched-by", "nobody")[0], 1)
            self.assertEqual(watch.found, {})


class StepsOfAValueTest(unittest.TestCase):
    def test_all_steps_of_a_value_read_no_table_whole(self) -> None:
        """The rows of tests/test_steps_of_a_value.py in a real store, with an open place and many rows that have nothing to do with it."""
        told = {**value_steps.STORY, **{(f"function.shop/z.py::other{n}", "reads", "table.shop/main/orders"): [(n, "", ())] for n in range(1, 60)}}
        gap = {"source": "shop", "rel": "uses_value", "reason": "value-unread", "from": value_steps.LIST, "raw": "orders.name", "candidates": json.dumps([value_steps.ORDER])}
        fills = (value_steps.FILL, "creates", "table.shop/main/score")
        told[fills] = [(5, "", ())]
        unread = {"source": "shop", "rel": "sets_value", "reason": "value-unread", "from": value_steps.FILL, "raw": "score.name", "candidates": json.dumps([value_steps.SCORE])}
        view = value_steps.view_of(told, gaps=[gap, unread])
        nodes, edges = view.full.neighbours([one for one, node in view.full.nodes.items() if node["type"] != "ticket"])
        pack = value_steps.PACK

        def whole(node: dict[str, Any]) -> str:
            needs = {name: "x" for name, kind in pack.node_types[node["type"]].fields.items() if kind.required}
            return json.dumps({**needs, **json.loads(node["attrs_json"])}, sort_keys=True)
        held, keys = {"origin": "extract", "confidence": "tool-checked"}, [f"edge:{e['src']}|{e['rel']}|{e['dst']}" for e in edges]
        rows = Rows.empty()
        rows.set_table("source", [{"name": name, "kind": "code", "location": name, "main_branch": "main", "settings_json": "{}"} for name in value_steps.NAMES])
        rows.set_table("node", [{"summary": "", **n, **held, "attrs_json": whole(n)} for n in nodes])
        rows.set_table("edge", [{**e, **held, **({"attrs_json": "{}"} if e["rel"] == "same_value" else {})} for e in edges])
        rows.set_table("evidence", [{**proof, "row_key": key, "seq": n} for key in keys for n, proof in enumerate(view.full.evidence(key), 1)])
        path = str(Path(self.enterContext(tempfile.TemporaryDirectory())) / "steps.db")
        SqliteStore(path).rebuild(rows, pack, "x")
        watch = Watch()
        with watch.on():
            view.full = view.current = SqliteStore(path)
            found = value_steps.look(view=view)
            before = watch.statements
            view.refuted_at = view.downgraded = value_steps.Known({})
            asked = AskedValues(value_steps.ALL, None, str, "", "", str, check_query)
            writers = writers_in(pack, view, value_steps.SCORE, [value_steps.FILL])
            named = [{"id": value_steps.SCORE, "type": "column", "label": "score.name"}]
            sources = [{"name": name, "kind": "code", "location": name, "main_branch": "main", "settings_json": "{}"} for name in value_steps.NAMES]
            fs = SimpleNamespace(resolve_path=lambda base, path: f"{base}/{path}", join_path=lambda *parts: "/".join(parts), exists=lambda path: False)
            verdict, = values_asked(view, pack, named, "can score.name be empty?", asked, sources, value_steps.Git(), fs, "kb")
        self.assertGreater(watch.statements, before + 5)
        self.assertEqual(verdict["can_be"]["said"], "unknown")
        self.assertEqual({(w.rel, w.if_empty) for w in writers}, {("creates", "row-left-out"), ("creates", "unconfirmed")})
        self.assertEqual(watch.found, {})
        self.assertEqual([(s.by, s.gives, s.if_empty, s.where) for s in found.steps], [(s.by, s.gives, s.if_empty, s.where) for s in value_steps.look().steps])
        self.assertEqual(value_steps.reasons(found)["open-place"], ("gap.shop/0", "gap.shop/1"))


class LookupsTest(OfAnExample):
    def read_in_parts(self, question: str) -> None:
        code, said = self.run_command(answer, question, "--in-parts", "--format", "json")
        self.assertEqual(code, 0, said)
        begun = (question, "--in-parts", "--of", json.loads(said)["reading"]["id"])
        code, part = self.run_command(answer, *begun, "--part", "1")
        self.assertEqual(code, 0, part)
        marks = " ".join(f"{mark}+" for mark in re.findall(r"^\[(\w+)\] ", part, re.M))
        code, said = self.run_command(answer, *begun, "--read", f"1: {marks}")
        self.assertEqual(code, 0, said)

    def test_a_whole_read_is_seen_and_a_search_is_not(self) -> None:
        conn = sqlite3.connect(self.kb / "kb.db")
        self.addCleanup(conn.close)
        for sql, tables in (
            ('SELECT "id" FROM "node"', ["node"]), ("SELECT count(*) FROM edge", ["edge"]), ("SELECT n.id FROM node n WHERE n.summary = 'x'", ["node"]),
            ("SELECT l.node_id FROM chunk_node l UNION ALL SELECT l.node_id FROM chunk_node_rule l", ["chunk_node", "chunk_node_rule"]),
            ("SELECT rowid FROM node_fts", ["node_fts"]), ("SELECT id FROM node WHERE id = 'x'", []), ("SELECT src FROM edge WHERE dst = 'x'", []),
            ("SELECT chunk_id FROM chunk WHERE text IS NULL", []), ("SELECT chunk_id FROM chunk ORDER BY chunk_id", ["chunk"]),
            ("SELECT rowid FROM node_fts WHERE node_fts MATCH 'x'", []), ("SELECT id FROM node WHERE id IN (SELECT value FROM json_each('[1]'))", []),
        ):
            with self.subTest(sql):
                self.assertEqual(whole_reads(conn, sql), tables)

    def test_the_members_of_a_group_are_read_together(self) -> None:
        asked: list[list[str]] = []

        class Store:
            def neighbours(self, ids, depth):
                asked.append(list(ids))
                return [{"id": i, "label": i.upper()} for i in ids if i != "gone"], []

            def edges_of(self, ids, rel=None, direction="both", depth=1):
                return self.neighbours(ids, depth=depth)[1]

        members = [f"n{i}" for i in range(450)] + ["gone"]
        nodes = NodesByKey(Store(), members)  # type: ignore[arg-type]
        self.assertEqual([m for m in members if m in nodes], members[:-1])
        self.assertEqual([len(ids) for ids in asked], [200, 200, 51])
        self.assertEqual((nodes["n7"]["label"], nodes.get("gone"), nodes.get("other")), ("N7", None, {"id": "other", "label": "OTHER"}))
        self.assertEqual(asked[3:], [["other"]])

    def test_a_path_is_the_same_as_with_all_relations(self) -> None:
        class Store:
            def __init__(self, edges):
                self.edges = edges

            def neighbours(self, ids, depth):
                return [], [e for e in self.edges if e["src"] in ids or e["dst"] in ids]

            def edges_of(self, ids, rel=None, direction="both", depth=1):
                return self.neighbours(ids, depth=depth)[1]

        def edges(*ends: str) -> list[dict[str, str]]:
            return [{"src": a, "rel": "calls", "dst": b} for a, b in sorted(ends)]

        two_ways = edges("az", "ay", "zb", "yb")  # a-y-b and a-z-b are equally long
        self.assertEqual([e["src"] + e["dst"] for e in path_between(Store(two_ways), ["a"], {"b"}, 4, ())], ["ay", "yb"])
        without = path_between(Store(two_ways), ["a"], {"b"}, 4, {"edge:a|calls|y"})
        self.assertEqual([e["src"] + e["dst"] for e in without], ["az", "zb"])
        rnd, found = random.Random(2), 0
        for _ in range(400):
            all_edges = edges(*{a + b for a, b in (rnd.sample("abcdefghij", 2) for _ in range(rnd.randint(4, 16)))})
            starts, ends, hops = rnd.sample("abcdefghij", rnd.randint(1, 2)), set(rnd.sample("abcdefghij", rnd.randint(1, 2))), rnd.randint(1, 4)
            path = path_between(Store(all_edges), starts, ends, hops, ())
            self.assertEqual(path, shortest_path(all_edges, starts, ends, hops))
            found += len(path) > 1
        self.assertGreater(found, 50)

    def test_questions(self) -> None:
        plan = self.kb.parent / "plan.json"
        plan.write_text(json.dumps(RELATION), encoding="utf-8")
        for more in ((), ("--include-refuted",)):  # makes the two views from all rows; every later question is looked at here
            self.assertEqual(self.run_command(query, "대출 기간", *more)[0], 0)
        watch = Watch()
        for command in (query, answer):
            for name, asked in {**ASKED, "relation": ("--plan", str(plan))}.items():
                with self.subTest(name, command=command.__name__):
                    before = watch.statements
                    with watch.on():
                        code, said = self.run_command(command, *asked)
                    self.assertEqual(code, 0, said)
                    self.assertGreater(watch.statements, before, "nothing was looked up")
        before = watch.statements
        with watch.on():
            self.assertEqual(self.run_command(query, "대출 기간", "--quick")[0], 0)
            self.assertEqual(self.run_command(query, "loans of books", "--quick")[0], 0)  # looks for the words without their endings
            self.assertEqual(self.run_command(query, "대출 기간", "--json", "--relations")[0], 0)
        self.assertGreater(watch.statements, before, "nothing was looked up")
        with watch.on():
            self.assertEqual(self.run_command(query, "--group-of", "reg.이용규칙")[0], 2)  # nothing is grouped here
            self.read_in_parts("대출 기간")
        known = {(table, who) for listed in (KNOWN, ON_PURPOSE) for who, tables in listed.items() for table in tables}
        new = {k: sql for k, sql in watch.found.items() if k not in known}
        self.assertFalse(new, f"read whole by SQLite {sqlite3.sqlite_version}, another version may choose another table:\n" + "\n".join(f"  {t} by {who}\n    {sql}" for (t, who), sql in sorted(new.items())))
        self.assertFalse(known - watch.found.keys(), f"no longer read whole by SQLite {sqlite3.sqlite_version}: take them out of the lists")


if __name__ == "__main__":
    unittest.main()
