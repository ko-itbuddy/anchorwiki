"""Which relation joins two things, for somebody who knows the two things and not its name."""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.store.sqlite_store import SqliteStore
from scripts import build, init, pack, record
from scripts._wiring import load_kb_context
from tests import sourced  # noqa: E402
from tests.test_files_opened import reading
from tests.test_map_kb import run as run_script
from tests.living_codec import read_rows, write_rows

SOME = {"origin": "agent", "confidence": "heuristic"}


class FittingRelations(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp()).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        cls.kb = str(cls.tmp / "kb")
        for script, args in ((init, ("--pack", "packs/code-repo")), (pack, ("add", "packs/jira-tickets")), (pack, ("add", "packs/ui-design"))):
            code, out, err = run_script(script.main, *args, "--kb", cls.kb)
            assert code == 0, out + err
        ctx = load_kb_context(cls.kb, sources="skip")
        cls.pack = ctx.pack
        for name, kind in (("ticket.a", "ticket"), ("ticket.b", "ticket"), ("fn.a", "function"), ("fn.b", "function")):
            attrs = {f: "x" for f, spec in ctx.pack.node_types[kind].fields.items() if spec.required}
            code, out, err = cls.write("node", {"id": name, "type": kind, "label": name, "summary": name, "attrs_json": attrs, **SOME})
            assert code == 0, out + err
        code, out, err = run_script(build.main, "--kb", cls.kb)
        assert code == 0, out + err
        cls.ticket = read_rows(ctx.codec, str(ctx.dump_dir)).get("node", ("ticket.a",))

    @classmethod
    def write(cls, table: str, row: dict) -> tuple[int, str, str]:
        return run_script(record.main, table, "--json", json.dumps(row), *sourced.a_line(cls.kb), "--kb", cls.kb)

    def between(self, a: str, b: str) -> tuple[int, str, str]:
        return run_script(record.main, "relations", "--between", a, b, "--kb", self.kb)

    def test_what_is_shown_can_be_written_as_it_stands(self) -> None:
        code, out, err = self.between("ticket.a", "fn.a")
        self.assertEqual(code, 0, err)
        self.assertRegex(out, r"(?m)^changes: ")
        rows = [json.loads(r) for r in re.findall(r"\{.*\}", out)]
        self.addCleanup(run_script, build.main, "--kb", self.kb)  # the others look items up in it
        self.assertIn({"src": "ticket.a", "rel": "changes", "dst": "fn.a"}, rows)
        for row in rows:
            with self.subTest(row["rel"]):
                code, _, err = self.write("edge", {**row, **SOME})
                self.assertEqual(code, 0, err)

    def test_the_other_order_gives_the_same_row(self) -> None:
        self.assertIn('{"src": "ticket.a", "rel": "changes", "dst": "fn.a"}', self.between("fn.a", "ticket.a")[1])

    def test_two_of_one_type_show_a_one_way_relation_in_both_directions(self) -> None:
        out = self.between("ticket.a", "ticket.b")[1]
        for src, dst in (("ticket.a", "ticket.b"), ("ticket.b", "ticket.a")):
            self.assertIn(json.dumps({"src": src, "rel": "blocks", "dst": dst}), out)

    def test_types_are_taken_too_and_every_one_that_fits_is_there(self) -> None:
        for a in self.pack.node_types:
            for b in ("function", "ticket"):
                code, out, _ = self.between(a, b)
                fits = {n for n, r in self.pack.rels.items() if not n.startswith("ext.") and (r.allows(a, b) or r.allows(b, a))}
                self.assertEqual((code, set(re.findall(r"(?m)^(\w+): ", out))), (0, fits), (a, b))

    def test_a_relation_of_tools_says_so(self) -> None:
        line = next(x for x in self.between("function", "function")[1].splitlines() if x.startswith("calls: "))
        self.assertIn("Tools write it", line)

    def test_a_refused_relation_names_those_that_fit(self) -> None:
        for rel, src, dst in (("modifies", "ticket.a", "fn.a"), ("blocks", "ticket.a", "fn.a"), ("changes", "fn.a", "ticket.a")):
            with self.subTest(rel=rel, src=src):
                code, _, err = self.write("edge", {"src": src, "rel": rel, "dst": dst, **SOME})
                self.assertEqual(code, 1)
                self.assertIn('{"src": "ticket.a", "rel": "changes", "dst": "fn.a"}', err)

    def test_items_are_found_by_key_and_no_file_is_read_whole(self) -> None:
        asked, connect = [], SqliteStore._connect

        def traced(store: SqliteStore):
            conn = connect(store)
            conn.set_trace_callback(asked.append)
            return conn

        self.assertEqual(self.between("ticket.a", "fn.a")[0], 0)  # whoever comes first after a write takes the files in
        with unittest.mock.patch.object(SqliteStore, "_connect", traced), reading(Path(self.kb)) as opened:
            self.assertEqual(self.between("ticket.a", "fn.a")[0], 0)
        self.assertEqual(dict(opened), {})
        of_nodes = [sql for sql in asked if re.search(r"(?i)\bfrom\s+\"?node\b", sql)]
        self.assertTrue(of_nodes, asked)
        conn = connect(load_kb_context(self.kb, sources="skip").store)
        self.addCleanup(conn.close)
        for sql in of_nodes:
            plan = [row[3] for row in conn.execute(f"EXPLAIN QUERY PLAN {sql}")]
            self.assertEqual([step for step in plan if step.startswith("SCAN") and not step.startswith("SCAN json_each ")], [], plan)  # the list of ids itself

    def test_an_older_store_says_what_to_do_and_types_still_work(self) -> None:
        kb = self.tmp / "older"
        shutil.copytree(self.kb, kb)
        ctx = load_kb_context(str(kb), sources="skip")
        rows = read_rows(ctx.codec, str(ctx.dump_dir))
        rows.upsert("node", {"id": "ticket.new", "type": "ticket", "label": "n", "summary": "n", "attrs_json": self.ticket["attrs_json"], **SOME})
        self.assertFalse(write_rows(ctx.codec, str(ctx.dump_dir), rows))
        code, _, err = run_script(record.main, "relations", "--between", "ticket.new", "fn.a", "--kb", str(kb))
        self.assertEqual(code, 1)
        self.assertIn("scripts/build.py", err)
        code, out, _ = run_script(record.main, "relations", "--between", "ticket", "function", "--kb", str(kb))
        self.assertEqual((code, "changes: " in out), (0, True))
        code, _, err = run_script(record.main, "edge", "--json", json.dumps({"src": "fn.a", "rel": "changes", "dst": "ticket.new", **SOME}), "--kb", str(kb))
        self.assertEqual(code, 1)
        self.assertIn('{"src": "ticket.new", "rel": "changes", "dst": "fn.a"}', err)

    def test_nothing_that_fits_and_nothing_that_is_known_are_said(self) -> None:
        alone = next(
            (a, b) for a in self.pack.node_types for b in self.pack.node_types
            if not any(r.allows(a, b) or r.allows(b, a) for r in self.pack.rels.values()))
        code, out, _ = self.between(*alone)
        self.assertEqual((code, "no relation joins" in out), (0, True))
        code, _, err = self.between("ticket.none", "function")
        self.assertEqual(code, 1)
        self.assertIn("'ticket.none'", err)
        self.assertNotIn("Traceback", err)


if __name__ == "__main__":
    unittest.main()
