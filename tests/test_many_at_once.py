"""Many rows in one run: what is needed once is made once, however many rows there are, and each is judged as if it came alone."""

from __future__ import annotations

import json
import os
import sys
import unittest
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402,F401
from gungye_wiki.adapters.store import living  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.application import gateway  # noqa: E402
from gungye_wiki.domain.changed_rows import ChangedRows, with_differences  # noqa: E402
from gungye_wiki.domain.model import TABLE_ORDER, Rows  # noqa: E402
from scripts import split  # noqa: E402
from test_changed_evidence import WikiCase  # noqa: E402
from test_peers import run  # noqa: E402
from test_split import SplitCase, row_of  # noqa: E402

LOAD = os.environ.get("GUNGYE_WIKI_LOAD_TESTS") == "1"
FEW, MANY = (5, 50) if LOAD else (2, 6)
STORED = 300 if LOAD else 55  # sections and rows that are there before: a change of MANY is a small one, as one of FEW is
WHOLE = 200 if LOAD else 40  # rows that nothing has around it: who gets so many walked all of a table
WALKED = ("node", "edge", "evidence", "review", "chunk", "chunk_node", "concept", "term")  # the tables that grow with a wiki


@contextmanager
def counted() -> Iterator[Counter[str]]:
    """How often the tables of a database were made, and which tables of a whole wiki were read from end to end. The database of
    the wiki takes one large change by being filled anew, once in a run: here it never does, for five and fifty are to be compared."""
    seen: Counter[str] = Counter()
    batches: list[Rows] = []
    make, table, begin = SqliteStore._make_tables, Rows.table, gateway.Batch.__init__

    def made(*given):  # noqa: ANN002, ANN202
        seen["tables made"] += 1
        return make(*given)

    def read(self, name):  # noqa: ANN001, ANN202
        found = table(self, name)
        whole = len(found) >= WHOLE or isinstance(self, ChangedRows) or any(self is rows for rows in batches)
        if whole and name in WALKED:
            seen[f"{name} read whole"] += 1
        return found

    def begun(self, *given):  # noqa: ANN001, ANN002, ANN202
        begin(self, *given)
        batches.append(self.rows)

    with mock.patch.object(SqliteStore, "_make_tables", staticmethod(made)), mock.patch.object(Rows, "table", read), \
            mock.patch.object(gateway.Batch, "__init__", begun), mock.patch.object(living, "WHOLE", 0):
        yield seen


def rule(name: str, section: int, **more: object) -> dict:
    return {"table": "node", "evidence": [f"guide:many.md:Part {section}"], "row": {
        "id": name, "type": "policy_rule", "label": name, "summary": f"what part {section} says", "origin": "agent",
        "confidence": "heuristic", "attrs_json": json.dumps({"doc_id": "many.md"}), **more}}


def joined(number: int) -> dict:
    return {"table": "edge", "evidence": [f"guide:many.md:Part {number}"], "row": {
        "src": f"old.{number}", "rel": "documents", "dst": "fn.rate", "origin": "agent", "confidence": "heuristic"}}


class ManyAtOnceTest(WikiCase):
    def setUp(self) -> None:
        super().setUp()
        parts = "".join(f"## Part {n}\n\nParagraph number {n} speaks of matter {n}.\n\n" for n in range(STORED))
        code = {f"{folder}/many{n}.py": "".join(f"def step{i}(x):\n    return x + {i}\n\n\n" for i in range(n)) for n in (FEW, MANY) for folder in ("code", f"code{n}")}
        self.publish({"docs/many.md": f"# Many\n\n{parts}", **code})
        for n in (FEW, MANY):
            self.ok("add_source", f"app{n}", str(self.user / f"code{n}"), "--kind", "code", "--branch", "main")
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as settings:
            settings.write(f'\n[fallback_ok]\napp{FEW} = "test"\napp{MANY} = "test"\n')
        for script in ("fetch", "ingest"):
            self.ok(script)
        self.function()
        self.ok("record", "many", "--file", self.file([rule(f"old.{n}", n) for n in range(STORED)]))
        self.ok("record", "concept", "--json", json.dumps({"key": "payback", "phrase": "payback", "confidence": "heuristic"}))
        self.before = self.dumps_now()

    def dumps_now(self) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in sorted((self.kb / "dumps").glob("*.sql"))}

    def back(self) -> None:
        for name in self.dumps_now():
            (self.kb / "dumps" / name).unlink()
        for name, data in self.before.items():
            (self.kb / "dumps" / name).write_bytes(data)

    def file(self, lines: list[dict]) -> str:
        path = self.scratch / "rows.jsonl"
        path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
        return str(path)

    def many(self, lines: list[dict]) -> list[str]:
        return ["record", "many", "--file", self.file(lines)]

    def items(self, count: int) -> list[str]:
        items = [{"ref": f"s{n}", "kind": "function", "name": f"step{n}", "repository": "app", "file": f"many{count}.py",
                  "line": 4 * n + 1, "passage": f"def step{n}(x):\n    return x + {n}"} for n in range(count)]
        path = self.scratch / "items.json"
        path.write_text(json.dumps({"format": 1, "tool": "old", "items": items}), encoding="utf-8")
        return ["import_items", str(path), "--apply"]

    def test_fifty_rows_ask_for_no_more_than_five(self) -> None:
        ways: dict[str, Callable[[int], list[str]]] = {
            "nodes": lambda n: self.many([rule(f"new.{i}", i) for i in range(n)]),
            "relations": lambda n: self.many([joined(i) for i in range(n)]),
            "words": lambda n: self.many([{"table": "term", "row": {
                "term": f"word{i}", "concept": "payback", "origin": "agent", "evidence": "said so", "confidence": "heuristic"}} for i in range(n)]),
            "import_items": self.items,
            "extract": lambda n: ["extract", "--source", f"app{n}"],
            "map": lambda n: ["map", "--source", f"app{n}", "--servers", "off"],
            "delete": lambda n: ["delete", *(f"node:old.{i}" for i in range(n)), "--reason", "no longer said", "--apply"],
        }
        for name, args in ways.items():
            with self.subTest(name):
                asked = {}
                for count in (FEW, MANY):
                    self.back()
                    given = args(count)
                    with counted() as asked[count]:
                        said = self.ok(*given)
                    self.assertNotEqual(self.dumps_now(), self.before, said)
                self.assertEqual(asked[MANY], asked[FEW])

    def test_the_rows_are_those_of_one_after_the_other(self) -> None:
        lines = [rule("new.a", 1), rule("new.b", 2), joined(3), rule("old.4", 5, summary="said anew"), rule("new.a", 7)]
        for line in lines:
            self.ok("record", line["table"], "--json", json.dumps(line["row"]), "--evidence", line["evidence"][0])
        single = self.stored()
        self.back()
        self.ok(*self.many(lines))
        many = self.stored()
        for table in ("node", "edge", "evidence", "term", "concept"):
            self.assertEqual(many.table(table), single.table(table), table)

    def test_every_wrong_line_is_named_and_nothing_is_written(self) -> None:
        total = 50
        lines = [rule(f"new.{n}", n) for n in range(total)]
        lines[3]["row"]["type"] = "no_such_type"
        lines[17]["evidence"] = ["guide:many.md:Part 999"]
        lines[30] = {**joined(1), "row": {**joined(1)["row"], "dst": "nobody"}}
        lines[44]["row"]["confidence"] = "confirmed"
        cp = self.cli(*self.many(lines))
        self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)
        self.assertEqual(self.dumps_now(), self.before)
        for number, why in ((4, "no_such_type"), (18, "Part 999"), (31, "nobody"), (45, "confirmed")):
            self.assertRegex(cp.stderr, rf"FAIL record line {number}: .*{why}")
        self.assertIn(f"nothing was written; 4 of {total}", cp.stderr)


class SplitManyTest(SplitCase):
    def test_fifty_items_ask_for_no_more_than_five(self) -> None:
        old = self.simple(*(row_of(f"rule.n{n}", "policy_rule", f"Rule number {n}", f"What rule {n} says", {"doc_id": "x.md"}) for n in range(MANY)))
        asked = {}
        for count in (FEW, MANY):
            rows = [part for n in range(count) for part in ("--row", f"rule.n{n}")]
            file = self.file(old, *rows, name=f"chosen{count}.md")
            with counted() as asked[count]:
                code, said = run(split, "--apply", str(file), "--to", str(self.tmp / f"new{count}"), "--kb", str(old))
            self.assertEqual(code, 0, said)
        self.assertEqual(asked[MANY], asked[FEW])


class ChangedRowsTest(unittest.TestCase):
    """A wiki with a few rows exchanged answers as a whole copy of it does."""

    def test_it_answers_like_a_copy(self) -> None:
        stored = Rows.empty()
        for n in range(6):
            stored.upsert("node", row_of(f"n{n}", "a" if n % 2 else "b", "", "", {}))
        self.assertEqual([n["id"] for n in stored.find("node", type="a")], ["n1", "n3", "n5"])
        copy, layered = stored.copy(), ChangedRows(stored)
        for rows in (copy, layered):
            rows.upsert("node", row_of("n3", "b", "other", "", {}))
            rows.upsert("node", row_of("n0a", "a", "", "", {}))
            self.assertTrue(rows.delete("node", ("n5",)))
            self.assertFalse(rows.delete("node", ("n9",)))
        for table in TABLE_ORDER:
            self.assertEqual(layered.table(table), copy.table(table))
        for wanted in ("a", "b", ("a", "b"), "c"):
            self.assertEqual(layered.find("node", type=wanted), copy.find("node", type=wanted))
        self.assertEqual([layered.get("node", (f"n{n}",)) for n in range(7)], [copy.get("node", (f"n{n}",)) for n in range(7)])
        self.assertEqual(layered.unlike(stored), copy.unlike(stored))
        self.assertEqual(with_differences(stored, copy.unlike(stored)).table("node"), copy.table("node"))
        self.assertEqual(len(stored.table("node")), 6)
        for (table, pk), (_, new) in layered.unlike(stored).items():
            stored.exchange(table, pk, new)
        self.assertEqual(stored.table("node"), copy.table("node"))
        self.assertEqual([n["id"] for n in stored.find("node", type="a")], ["n0a", "n1"])


if __name__ == "__main__":
    unittest.main()
