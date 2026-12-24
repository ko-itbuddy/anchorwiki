"""Every lookup that answers a question goes through an index: no table that grows with the wiki is read whole."""

from __future__ import annotations

import io
import json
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
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from hosted import accept_places  # noqa: E402
from scripts import answer, build, fetch, migrate, query  # noqa: E402
from scripts._filters import NodesByKey  # noqa: E402

LIBRARY = ROOT / "examples" / "town-library"
# As large as the pack and its settings, however much is written down.
SMALL = frozenset({"meta", "source", "node_type", "rel_type", "sqlite_master", "sqlite_schema", "schema_migration", "cache_entry"})  # the cache has a limit
RELATION = {"question": "이용규칙", "steps": [
    {"op": "Seed", "args": {"text": "이용규칙"}, "out": "s"},
    {"op": "Expand", "args": {"var": "s", "dir": "both", "depth": 2}, "out": "g"},
    {"op": "Output", "args": {"vars": ["g"]}, "out": "o"},
]}
ASKED = {
    "words": ("대출 기간",),
    "words of a passage": ("연체하면 어떻게 되나요",),
    "date": ("이용규칙", "--updated-since", "2020-01-01"),
    "date without words": ("--created-since", "2020-01-01", "--sort", "created"),
    "attribute": ("이용규칙", "--where", "effective_from >= 2025-01-01"),
    "attribute without words": ("--where", "effective_from >= 2025-01-01", "--sort", "effective_from"),
    "type": ("이용규칙", "--type", "regulation"),
}
EVERYTHING = {"chunk", "chunk_node", "concept", "concept_rel", "edge", "node", "node_concept", "review", "term"}
# Who asks > method of the store: the tables read whole on purpose, because the answer is about all of them.
ON_PURPOSE = {
    "parts_uc.py collect > load_all": {"chunk", "node"},  # a reading in parts says how many there are of all, and how many changed
}
# The same for faults. This may only get shorter: what is gone has to leave it.
KNOWN = {
    "answer_uc.py produce_answer > load_all": {"chunk"},  # the passages of the documents that are cited
    "parts_uc.py as_answer > load_all": {"chunk"},
    "query_uc.py execute_query > chunk_node_rules": {"chunk_node_rule"},
    "query_uc.py execute_query > holders": {"chunk_fts_key", "node_fts_key"},
    "query_uc.py execute_query > holding": {"chunk_fts_key", "node_fts_key", "term"},
    "query_uc.py execute_query > load_all": EVERYTHING,
    "query_uc.py execute_query > matching": {"node"},
    "query_uc.py execute_query > unknown": {"node"},
    "query_uc.py weigh > holders": {"chunk_fts_key", "node_fts_key"},
}
# Faults too, but which of the tables is read whole depends on the version of SQLite, so one of them is enough.
ONE_OF = {
    "query_uc.py execute_query > search_chunks": {"chunk_node", "chunk_node_rule", "node"},
    "query_uc.py word_scores > search_chunks": {"chunk_node", "chunk_node_rule", "node"},
}

_NAMED = re.compile(r'\b(?:FROM|JOIN)\s+"?(\w+)"?(?:\s+(?:AS\s+)?(?!(?:WHERE|JOIN|ON|LEFT|ORDER|GROUP|LIMIT|UNION|INNER)\b)(\w+))?', re.I)


def whole_reads(conn: sqlite3.Connection, sql: str) -> list[str]:
    """The tables, and search tables, that this statement reads from the first row to the last."""
    named: dict[str, list[str]] = {}
    for table, alias in _NAMED.findall(sql):
        named.setdefault(alias or table, []).append(table)  # two parts of a statement may use one alias for two tables
    found = []
    for (_, _, _, step) in conn.execute("EXPLAIN QUERY PLAN " + sql):
        if not (scan := re.match(r"SCAN (\w+)(.*)", step)):
            continue
        if "VIRTUAL TABLE" in scan[2] and not re.search(r"INDEX \d+:$", scan[2]):
            continue  # a search with MATCH, or a list that was handed over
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
            conn.set_trace_callback(lambda sql: self._look(real, path, sql))
            return conn

        with mock.patch.object(sqlite3, "connect", connect):
            yield

    def _look(self, real, path: str, sql: str) -> None:
        if not re.match(r"\s*(SELECT|WITH)\b", sql, re.I) or re.search(r"FROM 'main'\.'\w+_config'$", sql):
            return  # the second is what a search table asks itself
        stack = [f for f in reversed(traceback.extract_stack()) if Path(f.filename).parent.is_relative_to(ROOT) and Path(f.filename) != Path(__file__)]
        if any(f.name == "rebuild" for f in stack):
            return  # writes the database; answers nothing yet
        self.statements += 1
        in_store = [f.name for f in stack if f.filename.endswith("sqlite_store.py") and f.name.isidentifier() and not f.name.startswith("_")]
        caller = next((f for f in stack if not f.filename.endswith("sqlite_store.py")), None)
        who = f"{Path(caller.filename).name} {caller.name}" if caller else "?"
        try:
            conn = real(path)
            try:
                tables = whole_reads(conn, sql)
            finally:
                conn.close()
        except sqlite3.Error as error:  # an exception in here would be swallowed by sqlite3
            tables = [f"not explained ({error})"]
        for table in tables:
            self.found.setdefault((table, f"{who} > {in_store[0] if in_store else '?'}"), " ".join(sql.split())[:300])


class LookupsTest(unittest.TestCase):
    def setUp(self) -> None:
        home = Path(self.enterContext(tempfile.TemporaryDirectory())) / "town-library"
        shutil.copytree(LIBRARY, home, ignore=shutil.ignore_patterns("kb.db*", ".state"))
        self.kb = home / "kb"
        accept_places(self, self.kb, home)
        for command, *more in ((migrate, "--times", "--apply"), (fetch,), (build,)):
            code, said = self.run_command(command, *more)
            self.assertEqual(code, 0, said)

    def run_command(self, command, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = command.main([*args, "--kb", str(self.kb)])
        return code, out.getvalue()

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
            ('SELECT "id" FROM "node"', ["node"]), ("SELECT count(*) FROM edge", ["edge"]), ("SELECT n.id FROM node n WHERE n.label = 'x'", ["node"]),
            ("SELECT l.node_id FROM chunk_node l UNION ALL SELECT l.node_id FROM chunk_node_rule l", ["chunk_node", "chunk_node_rule"]),
            ("SELECT rowid FROM node_fts", ["node_fts"]), ("SELECT id FROM node WHERE id = 'x'", []), ("SELECT src FROM edge WHERE dst = 'x'", []),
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

        members = [f"n{i}" for i in range(450)] + ["gone"]
        nodes = NodesByKey(Store(), members)  # type: ignore[arg-type]
        self.assertEqual([m for m in members if m in nodes], members[:-1])
        self.assertEqual([len(ids) for ids in asked], [200, 200, 51])
        self.assertEqual((nodes["n7"]["label"], nodes.get("gone"), nodes.get("other")), ("N7", None, {"id": "other", "label": "OTHER"}))
        self.assertEqual(asked[3:], [["other"]])

    def test_questions(self) -> None:
        plan = self.kb.parent / "plan.json"
        plan.write_text(json.dumps(RELATION), encoding="utf-8")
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
        self.assertGreater(watch.statements, before, "nothing was looked up")
        with watch.on():
            self.assertEqual(self.run_command(query, "--group-of", "reg.이용규칙")[0], 2)  # nothing is grouped here
            self.read_in_parts("대출 기간")
        known = {(table, who) for listed in (KNOWN, ON_PURPOSE) for who, tables in listed.items() for table in tables}
        depends = {(table, who) for who, tables in ONE_OF.items() for table in tables}
        new = {k: sql for k, sql in watch.found.items() if k not in known | depends}
        self.assertFalse(new, f"read whole by SQLite {sqlite3.sqlite_version}, another version may choose another table:\n" + "\n".join(f"  {t} by {who}\n    {sql}" for (t, who), sql in sorted(new.items())))
        self.assertFalse(known - watch.found.keys(), f"no longer read whole by SQLite {sqlite3.sqlite_version}: take them out of the lists")
        self.assertFalse(ONE_OF.keys() - {who for _, who in watch.found}, f"no longer read whole by SQLite {sqlite3.sqlite_version}: take them out of ONE_OF")


if __name__ == "__main__":
    unittest.main()
