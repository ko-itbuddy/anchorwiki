"""`import_items.py`: what another tool wrote down comes over from one file, each row with a source, and nothing by a guess."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402,F401
from gungye_wiki.adapters.store.foreign_items import read_import_file  # noqa: E402
from gungye_wiki.application.import_items_uc import CodeNow, Outcome, import_items as store_items  # noqa: E402
from gungye_wiki.domain.imported import Item, NotTaken, Place, find_lines, marked, told_apart, unmarked  # noqa: E402
from scripts import import_items  # noqa: E402
from scripts._wiring import load_kb_context, make_evidence_adapters, make_vcs_by_kind  # noqa: E402
from test_changed_evidence import read_of  # noqa: E402
from test_fresh_read import GitKBCase, commit_push, git  # noqa: E402
from test_peers import run  # noqa: E402
from test_trust import Typed  # noqa: E402

HAS_JAVA = importlib.util.find_spec("tree_sitter_java") is not None
PAY = "def total(prices):\n    return sum(prices)\n\n\ndef charge(order):\n    amount = total(order.prices)\n    return amount\n"
PRICE = "class Price {\n    static Price of(int cents) {\n        return null;\n    }\n    static Price of(String text) {\n        return null;\n    }\n}\n"
TOTAL, CHARGE = "def total(prices):\n    return sum(prices)", "def charge(order):\n    amount = total(order.prices)"
TABLE = {"format": 1, "tool": "old", "items": [{"ref": "t", "kind": "table", "name": "t", "values": {"database": "d", "schema": "s"}}]}
CALLS = {"format": 1, "tool": "old", "items": [
    {"ref": ref, "kind": "function", "name": ref, "repository": "app", "file": "pay.py", "line": line, "passage": passage}
    for ref, line, passage in (("total", 1, TOTAL), ("charge", 5, CHARGE))], "relations": [
    {"from": "charge", "kind": "calls", "to": "total", "repository": "app", "file": "pay.py", "line": 6, "passage": "    amount = total(order.prices)"}]}
CALL = "edge:fn.app/pay.py::charge|calls|fn.app/pay.py::total"


def example(page: Path) -> tuple[str, dict]:
    """The code and the file of the guide."""
    blocks = page.read_text(encoding="utf-8").split("```")
    code, given = (next(b.removeprefix(kind) for b in blocks if b.startswith(kind)) for kind in ("python\n", "json\n"))
    return code, json.loads(given)


def method(ref: str, name: str, file: str, line: int, passage: str, **more: object) -> dict:
    return {"ref": ref, "kind": "function", "name": name, "repository": "app", "file": file, "line": line, "passage": passage, **more}


def looked(saw: str) -> dict:
    return {"by": "backend lead", "on": "2026-11-02", "verdict": "pass", "reason": "read it", "saw": saw}


class FileTest(unittest.TestCase):
    def read(self, text: str):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.json"
            path.write_text(text, encoding="utf-8")
            return read_import_file(path)[0]

    def test_a_wrong_field_is_named_with_its_line(self) -> None:
        with self.assertRaisesRegex(ValueError, r"line 4, items\[2\]\.lin: Extra inputs"):
            self.read('{"format": 1, "tool": "old", "items": [\n  {"ref": "a", "kind": "function",\n   "name": "a"},\n  {"ref": "b", "kind": "function", "name": "b", "lin": 3}]}')
        self.assertEqual(self.read('{"tool": "old", "format": 1, "items": [{"ref": "a",\n"kind": "table", "name": "a"}]}').items[0].lines, (1, 2))

    def test_lines_are_found_or_not_taken(self) -> None:
        self.assertEqual(find_lines(["x", "a", "b"], Place(file="f", line=1, passage="a\nb\n")), 2)
        self.assertEqual(find_lines(["a", "x", "a"], Place(file="f", line=3, passage="a")), 3)
        for lines, why in ((["x"], "no longer"), (["a", "x", "a"], "2 times")):
            with self.subTest(why), self.assertRaisesRegex(NotTaken, why):
                find_lines(lines, Place(file="f", line=2, passage="a"))

    def test_the_lines_have_to_be_those_of_the_owner(self) -> None:
        lines = ["def a():", "    return 1", "", "def b():", "    return 1"]
        spans = [(4, 5)]
        self.assertEqual(find_lines(lines, Place(file="f", line=2, passage="    return 1"), "b", spans), 5)  # the same text stands in `a` too
        self.assertEqual(find_lines(lines, Place(file="f", line=1, passage="\n".join(lines)), "b", spans), 1)  # holds its beginning
        with self.assertRaisesRegex(NotTaken, "begin at line 1, are no part of b: that is at 4 to 5"):
            find_lines(lines, Place(file="f", line=1, passage="def a():"), "b", spans)

    def test_the_mark_is_taken_off_and_the_branch_stays(self) -> None:
        anchor = {"commit": "c", "revision": "branch main"}
        self.assertEqual(marked(anchor, "old")["revision"], "branch main; imported from old")
        self.assertEqual(unmarked(marked(anchor, "old")), anchor)

    def test_a_signature_tells_functions_of_one_name_apart(self) -> None:
        def item(signature: tuple[str, ...] | None) -> Item:
            return Item("a", "function", "Price.of", Place(file="Price.java", passage="x"), (1, 1), signature)

        known = ["Price.of(int)", "Price.of(String)"]
        self.assertEqual(told_apart(item(("String",)), known), "Price.of(String)")
        for signature in (None, ("long",)):
            with self.assertRaisesRegex(NotTaken, r"of\(String\), of\(int\)"):
                told_apart(item(signature), known)


class ImportItemsTest(GitKBCase):
    def start_with(self, files: dict[str, str], given: dict) -> str:
        """The code and the file are committed and registered. Returns the path of the file."""
        commit_push(self.author, {**{f"code/{name}": text for name, text in files.items()}, "code/old-wiki.json": json.dumps(given, indent=1)}, "change")
        git(self.user, "pull", "-q", "origin", "main")
        self.ok("add_source", "app", str(self.user / "code"), "--kind", "code", "--branch", "main")
        return str(self.user / "code" / "old-wiki.json")

    def dumps_now(self) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in (self.kb / "dumps").rglob("*.sql")}

    def rows(self) -> dict[str, dict]:
        from scripts._wiring import load_kb_context

        ctx = load_kb_context(str(self.kb), sources="skip")
        with ctx.codec.look(str(ctx.dump_dir)) as seen:
            rows = seen.everything()
        return {**{f"node:{n['id']}": n for n in rows.table("node")}, **{f"edge:{e['src']}|{e['rel']}|{e['dst']}": e for e in rows.table("edge")},
                **{f"review:{r['row_key']}": r for r in rows.table("review")}, **{f"evidence:{e['row_key']}": e for e in rows.table("evidence")}}

    def test_the_example_of_the_guide(self) -> None:
        code, given = example(ROOT / "docs" / "guide" / "import-items.md")
        self.assertEqual((code, given), example(ROOT / "docs" / "guide" / "en" / "import-items.md"))
        given["names"]["repositories"] = {"shop-api": "app"}
        file, before = self.start_with({"pay.py": code}, given), self.dumps_now()
        counts = "new: 3 item(s), 2 relation(s); of these 2 only in the imported list"
        said = self.ok("import_items", file)
        self.assertIn(counts, said)
        self.assertIn("whole reviews in the file: 1 by backend lead; not taken", said)
        self.assertEqual(self.dumps_now(), before)
        self.assertIn(counts, self.ok("import_items", file, "--apply"))
        rows, stored = self.rows(), self.dumps_now()
        self.assertEqual((sum(key.startswith("node:") for key in rows), sum(key.startswith("edge:") for key in rows)), (3, 2))
        self.assertIn("there already: 3 item(s), 2 relation(s)", self.ok("import_items", file, "--apply"))
        self.assertEqual(self.dumps_now(), stored)
        # the file alone confirms nothing, also with a whole review
        self.assertEqual({row["confidence"] for key, row in rows.items() if key.startswith(("node:", "edge:"))}, {"heuristic"})
        self.assertFalse([key for key in rows if key.startswith("review:")])
        # no line of code: its own place in the file, and it says so; tables use the same id as the static map
        table = rows["node:table.shop/shop/orders"]
        self.assertEqual(table["confidence"], "heuristic")
        self.assertIn("only in the imported list", table["summary"])
        self.assertIn("old-wiki.json", rows["evidence:node:table.shop/shop/orders"]["locator_json"])
        # the call says where it came from, and the check takes it
        self.assertEqual(rows[CALL]["origin"], "agent")
        self.assertIn("imported from old-wiki", rows[f"evidence:{CALL}"]["anchor_json"])
        self.ok("build")
        self.assertIn("[옮겨 옴: old-wiki]", self.ok("answer", "charge"))
        checked = next(line for line in self.cli("check").stdout.splitlines() if "C16_hand_relations" in line)
        self.assertFalse(checked.startswith("FAIL"), checked)
        self.assertIn("came by import and nobody has checked them", checked)

    def reviewed(self) -> str:
        return self.start_with({"pay.py": PAY}, {"format": 1, "tool": "old", "items": [
            method("a", "total", "pay.py", 1, TOTAL, review=looked(TOTAL)), method("b", "charge", "pay.py", 5, CHARGE, review=looked("def charge(x):"))]})

    def test_a_person_takes_the_reviews_that_hold(self) -> None:
        """Also of rows that an import stored before."""
        file = self.reviewed()
        self.ok("import_items", file, "--apply")
        with mock.patch.object(sys, "stdin", Typed("y\n")):
            code, said = run(import_items, file, "--apply", "--with-reviews", "--kb", str(self.kb))
        self.assertEqual(code, 0, said)
        self.assertIn("1 by backend lead", said)
        rows = self.rows()
        self.assertEqual([rows[f"node:fn.app/pay.py::{name}"]["confidence"] for name in ("total", "charge")], ["confirmed", "heuristic"])
        self.assertEqual(rows["review:node:fn.app/pay.py::total"]["reviewer_checklist_version"], "imported:backend lead")

    def test_every_review_of_the_file_is_accounted_for(self) -> None:
        """Of rows of the scan, of an earlier import and of a person that are there already."""
        def queue(ref: str, line: int, passage: str, **more: object) -> dict:
            return {**method(ref, ref, "pay.py", line, passage, **more), "kind": "queue"}

        def holds(a: str, b: str, line: int, passage: str) -> dict:
            return {"from": a, "kind": "contains", "to": b, "repository": "app", "file": "pay.py", "line": line, "passage": passage, "review": looked(passage)}

        module = {**method("m", "pay", "pay.py", 1, "def total(prices):"), "kind": "module"}
        first = {"format": 1, "tool": "old", "items": [module, method("a", "total", "pay.py", 1, TOTAL), queue("sums", 7, "    return amount")],
                 "relations": [holds("m", "a", 1, "def total(prices):")]}
        again = {"format": 1, "tool": "old", "items": [
            {**module, "review": looked("def total(prices):")}, method("a", "total", "pay.py", 1, TOTAL, review=looked(TOTAL)),
            method("b", "charge", "pay.py", 5, CHARGE, review=looked(CHARGE)), queue("sums", 7, "    return amount", review=looked("    return 0"))],
            "relations": [holds("m", "a", 1, "def total(prices):"), holds("m", "b", 5, "def charge(order):")]}
        file = self.start_with({"pay.py": PAY, "first.json": json.dumps(first, indent=1)}, again)
        self.ok("import_items", str(Path(file).with_name("first.json")), "--apply")
        ctx = load_kb_context(str(self.kb), sources="skip")
        with ctx.codec.change(str(ctx.dump_dir)) as unit:  # as reading the code stores it
            unit.put("node", [{"id": "fn.app/pay.py::charge", "type": "function", "label": "charge", "summary": "charge",
                               "attrs_json": json.dumps({"path": "pay.py", "symbol": "charge"}), "origin": "extract", "confidence": "tool-checked"}])
            unit.keep()
        by_hand = {"src": "mod.app/pay.py", "rel": "contains", "dst": "fn.app/pay.py::charge", "origin": "agent", "confidence": "heuristic"}
        self.ok("record", "edge", "--json", json.dumps(by_hand), "--evidence", "app:pay.py:5-5")

        said = self.ok("import_items", file, "--all")
        self.assertIn("reviews in the file: 6 = 4 that hold and are not taken + 1 that do not hold + 1 not used", said)
        self.assertIn("function charge: already certain from the code", said)
        self.assertIn("queue sums: the lines that its review looked at are not those that stand there now", said)

        done = self.taken_with_reviews(file)
        self.assertEqual((done.in_file, done.confirmed, len(done.unconfirmed), [one.why for one in done.unused]), (6, 4, 1, ["already certain from the code"]))
        rows = self.rows()
        self.assertEqual(rows["edge:mod.app/pay.py|contains|fn.app/pay.py::charge"]["confidence"], "confirmed")
        self.assertEqual(rows["node:fn.app/pay.py::charge"]["summary"], "charge")

    def test_lines_of_another_function_are_not_taken(self) -> None:
        """Nor a relation that needs the item, nor a call that is cited outside of its caller; and no review confirms one."""
        given = {"format": 1, "tool": "old", "items": [
            method("total", "total", "pay.py", 1, TOTAL, review=looked(TOTAL)), method("charge", "charge", "pay.py", 1, "def total(prices):", review=looked("def total(prices):")),
            method("refund", "refund", "pay.py", 10, "    return charge(order)")], "relations": [
            {"from": "charge", "kind": "calls", "to": "total", "repository": "app", "file": "pay.py", "line": 6, "passage": "    amount = total(order.prices)"},
            {"from": "refund", "kind": "calls", "to": "total", "repository": "app", "file": "pay.py", "line": 6, "passage": "    amount = total(order.prices)",
             "review": looked("    amount = total(order.prices)")}]}
        file = self.start_with({"pay.py": PAY + "\n\ndef refund(order):\n    return charge(order)\n"}, given)
        for said in (self.ok("import_items", file), self.ok("import_items", file, "--apply")):
            self.assertIn("not taken over: 3", said)
            self.assertIn("function charge: its lines, which begin at line 1, are no part of charge: that is at 5 to 7", said)
            self.assertIn("charge calls total: the item 'charge' was not taken over", said)
            self.assertIn("refund calls total: its lines, which begin at line 6, are no part of refund", said)
        done = self.taken_with_reviews(file)
        self.assertEqual([one.why for one in done.passed], ["app:pay.py:1-2"])
        self.assertEqual({key for key, row in self.rows().items() if row.get("confidence") == "confirmed"}, {"node:fn.app/pay.py::total"})

    def test_a_review_of_what_no_parser_reads_confirms_nothing(self) -> None:
        text = "func charge() {\n}\n"
        file = self.start_with({"pay.go": text}, {"format": 1, "tool": "old", "items": [method("a", "charge", "pay.go", 1, "func charge() {", review=looked("func charge() {"))]})
        done = self.taken_with_reviews(file)
        self.assertEqual((done.confirmed, done.passed, [one.why for one in done.unconfirmed]),
                         (0, [], ["no parser reads pay.go, so nobody can say that these lines are its own"]))
        self.assertEqual(self.rows()["node:fn.app/pay.go::charge"]["confidence"], "heuristic")

    def taken_with_reviews(self, file: str) -> Outcome:
        """What is stored once a person has said yes: below the question, so without a terminal."""
        ctx = load_kb_context(str(self.kb), sources="read")
        with ctx.codec.look(str(ctx.dump_dir)) as seen:
            code = CodeNow(ctx.fs, seen.everything(), ctx.pack, make_vcs_by_kind()["code"], make_evidence_adapters(ctx.kb_dir)["code"], str(ctx.kb_dir))
        return store_items(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows, code, read_import_file(Path(file))[0], "no place", write=True, with_reviews=True)

    def test_the_question_names_what_gets_confirmed(self) -> None:
        names = [f"part{n:02d}" for n in range(23)]
        code = "".join(f"def {name}():\n    return {name!r}\n\n" for name in names)
        given = {"format": 1, "tool": "old", "items": [
            method(name, name, "parts.py", 3 * n + 1, f"def {name}():", review=looked(f"def {name}():")) for n, name in enumerate(names)]}
        file = self.start_with({"parts.py": code}, given)
        with mock.patch.object(sys, "stdin", Typed("n\n")):
            said = run(import_items, file, "--apply", "--with-reviews", "--kb", str(self.kb))[1]
            every = run(import_items, file, "--apply", "--with-reviews", "--all", "--kb", str(self.kb))[1]
        self.assertIn("the lines they cite: 23", said)
        self.assertIn("function part00: app:parts.py:1-1", said)
        self.assertIn("function part19: app:parts.py:58-58", said)
        self.assertNotIn("part20", said)
        self.assertIn("and 3 more; --all names each", said)
        self.assertIn("function part22: app:parts.py:67-67", every)

    def test_a_file_cannot_speak_for_a_person(self) -> None:
        """Its review holds and names a person: alone it counts for nothing."""
        forged = {**looked(TOTAL), "by": "person"}
        file = self.start_with({"pay.py": PAY}, {"format": 1, "tool": "old", "items": [method("a", "total", "pay.py", 1, TOTAL, review=forged)]})
        code, said = run(import_items, file, "--apply", "--kb", str(self.kb))
        self.assertEqual(code, 0, said)
        self.assertIn("whole reviews in the file: 1 by person; not taken", said)
        rows = self.rows()
        self.assertEqual(rows["node:fn.app/pay.py::total"]["confidence"], "heuristic")
        self.assertFalse([key for key in rows if key.startswith("review:")])

    def test_a_no_and_a_pipe_write_nothing(self) -> None:
        file, before = self.reviewed(), self.dumps_now()
        for stdin in (Typed("n\n"), io.StringIO("y\n")):
            with mock.patch.object(sys, "stdin", stdin):
                self.assertEqual(run(import_items, file, "--apply", "--with-reviews", "--kb", str(self.kb))[0], 4)
        self.assertEqual(self.dumps_now(), before)

    def test_no_model_gets_a_call_by_an_import(self) -> None:
        """Neither a verdict nor new evidence, on the relation or in place of the marked one, opens it."""
        self.ok("import_items", self.start_with({"pay.py": PAY}, CALLS), "--apply")
        edge = {"src": "fn.app/pay.py::charge", "rel": "calls", "dst": "fn.app/pay.py::total", "origin": "agent", "confidence": "heuristic"}
        marked_one = self.rows()[f"evidence:{CALL}"]
        proof = {**marked_one, "anchor_json": json.dumps(unmarked(json.loads(marked_one["anchor_json"])))}
        for args in (("record", "edge", "--json", json.dumps(edge), "--evidence", "app:pay.py:6-6"), ("record", "evidence", "--json", json.dumps(proof)),
                     ("review", "add", "--row-key", CALL, *read_of(self.kb, CALL), "--verdict", "pass", "--reason", "read"), ("promote", CALL)):
            with self.subTest(args[:2]):
                done = self.cli(*args)
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertIn("was taken over from 'old'", done.stdout + done.stderr)

    def test_moved_lines_are_followed_and_lost_ones_listed(self) -> None:
        given = {"format": 1, "tool": "old", "items": [
            method("a", "total", "pay.py", 1, TOTAL), method("b", "charge", "pay.py", 5, "def charge(order):\n    amount = 0", review=looked("def charge(order):\n    amount = 0"))]}
        file = self.start_with({"pay.py": "# prices\n\n" + PAY}, given)
        said = self.ok("import_items", file, "--apply")
        self.assertIn("function charge: its lines are no longer in pay.py", said)
        rows = self.rows()
        self.assertEqual(json.loads(rows["evidence:node:fn.app/pay.py::total"]["locator_json"])["line"], 3)
        self.assertNotIn("node:fn.app/pay.py::charge", rows)

    @unittest.skipUnless(HAS_JAVA, "parsers missing")
    def test_two_functions_of_one_name_stay_two(self) -> None:
        given = {"format": 1, "tool": "old", "items": [
            method("a", "Price.of", "Price.java", 2, "    static Price of(int cents) {", signature=["int"]),
            method("b", "Price.of", "Price.java", 5, "    static Price of(String text) {", signature=["String"])]}
        self.ok("import_items", self.start_with({"Price.java": PRICE}, given), "--apply")
        self.assertLessEqual({"node:fn.app/Price.java::Price.of(int)", "node:fn.app/Price.java::Price.of(String)"}, set(self.rows()))

    def test_nobody_else_writes_the_mark(self) -> None:
        """A call stays closed to a model, whatever its evidence says."""
        given = {"format": 1, "tool": "old", "items": [method("a", "total", "pay.py", 1, TOTAL), method("b", "charge", "pay.py", 5, CHARGE)]}
        file = self.start_with({"pay.py": PAY}, given)
        self.ok("import_items", file, "--apply")
        edge = {"src": "fn.app/pay.py::charge", "rel": "calls", "dst": "fn.app/pay.py::total", "origin": "agent", "confidence": "heuristic"}
        proof = self.rows()["evidence:node:fn.app/pay.py::charge"]
        self.assertIn("imported from old", proof["anchor_json"])
        claim = json.dumps({column: proof[column] for column in ("kind", "source", "locator_json", "anchor_json")})
        said = self.cli("record", "edge", "--json", json.dumps(edge), "--evidence", claim)
        self.assertIn("drawn by tools", said.stderr)
        node = {"id": "fn.app/pay.py::other", "type": "module", "label": "o", "summary": "o", "attrs_json": '{"path": "pay.py"}', "origin": "agent", "confidence": "heuristic"}
        self.ok("record", "node", "--json", json.dumps(node), "--evidence", claim)
        self.assertNotIn("imported", self.rows()["evidence:node:fn.app/pay.py::other"]["anchor_json"])

    def test_an_item_without_a_line_cites_the_committed_file(self) -> None:
        self.assertIn("1 only in the imported list", self.ok("import_items", self.start_with({}, TABLE)))

    def test_an_item_without_a_line_needs_the_file_committed(self) -> None:
        file = self.start_with({}, TABLE)
        Path(file).write_text(json.dumps(TABLE), encoding="utf-8")
        self.assertIn("commit that file as it is now, and push it", self.ok("import_items", file))
        alone = self.scratch / "old.json"
        alone.write_text(json.dumps(TABLE), encoding="utf-8")
        self.assertIn("scripts/add_source.py", self.ok("import_items", str(alone)))

    def test_large_file_functions_and_relations_are_imported(self) -> None:
        filler = "# " + ("x" * 200) + "\n"
        large = PAY + "\n" + (filler * 1_100)
        self.assertGreater(len(large), 200_000)
        given = {
            "format": 1,
            "tool": "old",
            "items": [method("total", "total", "big.py", 1, TOTAL), method("charge", "charge", "big.py", 5, CHARGE)],
            "relations": [{
                "from": "charge", "kind": "calls", "to": "total", "repository": "app",
                "file": "big.py", "line": 6, "passage": "    amount = total(order.prices)",
            }],
        }
        file = self.start_with({"big.py": large}, given)
        said = self.ok("import_items", file, "--apply")
        self.assertIn("not taken over: 0", said)
        rows = self.rows()
        self.assertIn("node:fn.app/big.py::total", rows)
        self.assertIn("node:fn.app/big.py::charge", rows)
        self.assertIn("edge:fn.app/big.py::charge|calls|fn.app/big.py::total", rows)

    def test_deeply_nested_file_gives_depth_reason_without_extra_map_hint(self) -> None:
        deep = "class A{" * 101 + "}" * 101 + "\ndef helper():\n    return 1\n"
        given = {"format": 1, "tool": "old", "items": [method("h", "helper", "deep.py", 2, "def helper():")]}
        file = self.start_with({"deep.py": deep}, given)
        said = self.ok("import_items", file)
        self.assertIn("nested too deeply", said)
        self.assertNotIn("--extra map", said)

    def test_missing_parser_gives_install_hint(self) -> None:
        from gungye_wiki.adapters.route_map.syntax import MissingParsers

        given = {"format": 1, "tool": "old", "items": [method("t", "total", "pay.py", 1, TOTAL)]}
        file = self.start_with({"pay.py": PAY}, given)
        with mock.patch.dict(os.environ, {"GUNGYE_WIKI_TESTS_OWN_PROCESS": "0"}), mock.patch("gungye_wiki.adapters.call_graph.definitions.parse_code", side_effect=MissingParsers("none")):
            said = self.ok("import_items", file)
        self.assertIn("gye install parsers --yes", said)
        self.assertIn("--extra map", said)

    def test_table_and_route_merge_with_map_drawn_nodes(self) -> None:
        from gungye_wiki.domain.db_schema import table_id
        from gungye_wiki.domain.node_id import new_id
        from scripts._wiring import load_kb_context

        table_node_id = table_id(("shop-ddl", "shop", "orders"))
        route_node_id = new_id("route", "app", "GET /orders")
        given = {
            "format": 1,
            "tool": "old-wiki",
            "items": [
                {"ref": "fn1", "kind": "function", "name": "charge", "repository": "app", "file": "pay.py", "line": 5, "passage": CHARGE},
                {"ref": "t1", "kind": "table", "name": "orders", "values": {"database": "shop-ddl", "schema": "shop"}},
                {"ref": "r1", "kind": "route", "name": "orders", "repository": "app", "file": "pay.py", "line": 5, "passage": CHARGE,
                 "values": {"method": "GET", "path": "/orders"}},
            ],
            "relations": [
                {"from": "fn1", "kind": "reads", "to": "t1"},
                {"from": "fn1", "kind": "requests", "to": "r1"},
            ],
        }
        file = self.start_with({"pay.py": PAY}, given)
        ctx = load_kb_context(str(self.kb), sources="skip")
        with ctx.codec.change(str(ctx.dump_dir)) as unit:
            unit.put("node", [
                {"id": table_node_id, "type": "table", "label": "orders", "summary": "map orders",
                 "attrs_json": json.dumps({"database": "shop-ddl", "schema": "shop"}), "origin": "extract", "confidence": "tool-checked"},
                {"id": route_node_id, "type": "route", "label": "GET /orders", "summary": "map route",
                 "attrs_json": json.dumps({"method": "GET", "path": "/orders"}), "origin": "extract", "confidence": "tool-checked"},
            ])
            unit.keep()
        trial = self.ok("import_items", file)
        self.assertIn("new: 1 item(s), 2 relation(s)", trial)
        self.assertIn("there already: 2 item(s), 0 relation(s)", trial)
        self.ok("import_items", file, "--apply")
        rows = self.rows()
        tables = [r for k, r in rows.items() if k.startswith("node:") and r["type"] == "table"]
        routes = [r for k, r in rows.items() if k.startswith("node:") and r["type"] == "route"]
        self.assertEqual([t["id"] for t in tables], [table_node_id])
        self.assertEqual(tables[0]["summary"], "map orders")
        self.assertEqual([r["id"] for r in routes], [route_node_id])
        self.assertEqual(routes[0]["summary"], "map route")
        self.assertIn(f"edge:fn.app/pay.py::charge|reads|{table_node_id}", rows)
        self.assertIn(f"edge:fn.app/pay.py::charge|requests|{route_node_id}", rows)


if __name__ == "__main__":
    unittest.main()
