"""`record.py many --file`: many rows in one call, checked like single rows, all written or none."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402,F401
from test_changed_evidence import WikiCase  # noqa: E402

PLACE = "guide:rules.md:Refund rule"
CODE = "app:rates.py:1-3"
# What the time of a write and the number it gives a row differ by.
VARIES = ("row_time.sql", "note.sql")


def rule(name: str, **more: object) -> dict:
    row = {"id": name, "type": "policy_rule", "label": name, "summary": "a refund can be asked for in time",
           "origin": "agent", "confidence": "heuristic", "attrs_json": json.dumps({"doc_id": "rules.md"})}
    return {**row, **more}


def node(name: str, *places: str, **more: object) -> dict:
    return {"table": "node", "row": rule(name, **more), "evidence": list(places or (PLACE,))}


class RecordManyTest(WikiCase):
    def file(self, *lines: object) -> str:
        path = self.scratch / "rows.jsonl"
        path.write_text("".join((line if isinstance(line, str) else json.dumps(line)) + "\n" for line in lines), encoding="utf-8")
        return str(path)

    def many(self, *lines: object):
        return self.cli("record", "many", "--file", self.file(*lines))

    def dumps(self) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in sorted((self.kb / "dumps").glob("*.sql"))}

    def said(self) -> dict[str, list[dict]]:
        """The stored rows without the numbers that a write gives them."""
        rows = self.stored()
        return {table: sorted(rows.table(table), key=json.dumps) for table in ("node", "edge", "evidence")}

    def test_many_rows_are_stored_as_one_by_one_would_store_them(self) -> None:
        before = {name: (self.kb / "dumps" / name).read_bytes() for name in self.dumps()}
        function = {"id": "fn.rate", "type": "function", "label": "rate", "summary": "gives the rate back", "origin": "owner",
                    "confidence": "heuristic", "attrs_json": json.dumps({"path": "rates.py", "symbol": "rate"})}
        self.record(function, CODE)
        single_function = {"table": "node", "row": function, "evidence": [CODE]}
        self.record(rule("rule.a"), PLACE)
        edge = {"src": "rule.a", "rel": "documents", "dst": "fn.rate", "origin": "agent", "confidence": "heuristic"}
        self.ok("record", "edge", "--json", json.dumps(edge), "--evidence", PLACE)
        single = self.said()
        for name in self.dumps():
            (self.kb / "dumps" / name).unlink()
        for name, data in before.items():
            (self.kb / "dumps" / name).write_bytes(data)

        cp = self.many(single_function, node("rule.a"), {"table": "edge", "row": edge, "evidence": [PLACE]})

        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
        self.assertIn("ok record many rows=3", cp.stdout)
        self.assertLessEqual(len(cp.stdout.splitlines()), 4)
        self.assertEqual(self.said(), single)

    def test_one_refused_row_leaves_every_file_as_it_was_and_each_is_named(self) -> None:
        before = self.dumps()

        cp = self.many(node("rule.a"), node("rule.b", confidence="confirmed"), node("rule.c"),
                       {"table": "node", "row": rule("rule.d", type="no_such_type")}, "not json",
                       node("rule.e", "guide:rules.md:No such heading"))

        self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)
        self.assertEqual(self.dumps(), before)
        for line in (2, 4, 5, 6):
            self.assertIn(f"FAIL record line {line}: ", cp.stderr)
        for line in (1, 3):
            self.assertNotIn(f"line {line}:", cp.stderr)
        self.assertIn("confirmed", cp.stderr)
        self.assertIn("nothing was written; 4 of 6", cp.stderr)
        self.assertNotIn("ok record", cp.stdout)

    def test_what_a_single_call_does_not_take_is_refused_in_a_file_too(self) -> None:
        before = self.dumps()
        lines = [
            {"table": "review", "row": {"row_key": "node:rule.a"}},
            {"table": "schema_migration", "row": {}},
            {"table": "source", "row": {"name": "other", "kind": "doc"}},
            {"table": "nothing", "row": {}},
            {"table": "node", "row": rule("rule.a"), "evidance": [PLACE]},
            {"table": "node", "row": rule("rule.a"), "evidence": PLACE},
            {"table": "edge", "row": {}, "keywords": "refund"},
            ["not", "an", "object"],
        ]

        cp = self.many(*lines)

        self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)
        self.assertEqual(self.dumps(), before)
        for line in range(1, len(lines) + 1):
            self.assertIn(f"FAIL record line {line}: ", cp.stderr)

    def test_a_file_without_rows_or_that_is_not_there_writes_nothing(self) -> None:
        for args in (("--file", self.file("")), ("--file", str(self.scratch / "none.jsonl")), ()):
            cp = self.cli("record", "many", *args)
            self.assertEqual(cp.returncode, 2, (args, cp.stdout, cp.stderr))

    def test_a_row_that_names_a_deleted_one_is_refused_by_line(self) -> None:
        self.record(rule("rule.a"), PLACE)
        self.ok("delete", "node:rule.a", "--reason", "recorded by mistake", "--apply")
        before = self.dumps()

        cp = self.many(node("rule.b"), node("rule.a"))

        self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)
        self.assertIn("FAIL record line 2: ", cp.stderr)
        self.assertIn("restore.py", cp.stderr)
        self.assertEqual(self.dumps(), before)

    def test_a_value_that_may_not_be_stored_is_refused_by_line_and_the_next_do_not_see_its_row(self) -> None:
        before = self.dumps()
        value = "AKIA" + "ABCDEFGHIJKLMNOP"
        function = {"id": "fn.rate", "type": "function", "label": "rate", "summary": "gives the rate back", "origin": "owner",
                    "confidence": "heuristic", "attrs_json": json.dumps({"path": "rates.py", "symbol": "rate"})}
        edge = {"src": "rule.b", "rel": "documents", "dst": "fn.rate", "origin": "agent", "confidence": "heuristic"}

        cp = self.many({"table": "node", "row": function, "evidence": [CODE]}, node("rule.b", summary=f"the key is {value}"),
                       {"table": "edge", "row": edge, "evidence": [PLACE]})

        self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)
        self.assertRegex(cp.stderr, "line 3: .*rule[.]b")
        self.assertIn("nothing was written; 2 of 3", cp.stderr)
        for line in (2, 3):
            self.assertIn(f"FAIL record line {line}: ", cp.stderr)
        self.assertNotIn(value, cp.stdout + cp.stderr)
        self.assertEqual(self.dumps(), before)


del WikiCase  # its cases run in its own file

if __name__ == "__main__":
    unittest.main()
