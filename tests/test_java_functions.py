"""A Java function is called with the types of its parameters, and its row stays its row when they change."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.call_graph.reader import JavaCallReader
from gungye_wiki.adapters.call_graph.sites import parse_code
from gungye_wiki.adapters.clock import FixedClock
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.adapters.vcs.git_facts import command_scope
from gungye_wiki.application.gateway import init_kb, record_row
from gungye_wiki.application.map_kb_uc import _Translator
from gungye_wiki.application.map_write_uc import write_map
from gungye_wiki.application.review_uc import add_review_verdict, promote_row
from gungye_wiki.domain.code_map import CodeMap, CodePlace, MapCall, SourceIndex
from gungye_wiki.domain.qualified_name import without_types
from gungye_wiki.domain.row_hash import latest_verdicts
from gungye_wiki.domain.row_time import times_of
from scripts._wiring import make_evidence_adapters, make_vcs_by_kind
from tests.test_lsp import HAS_PARSERS
from tests.test_map_write import PACK, commit, git
from tests.test_renamed_definitions import EARLY, LATE, ROOT
from tests.hashes import sha_of  # noqa: E402
from tests.living_codec import WikiCodec, read_rows, whole_state, write_rows  # noqa: E402

FILE = "src/P.java"


def java(*methods: tuple[str, ...]) -> str:
    """A class with `pay` and one method per (parameters, what only it says, its name when that is not `of`)."""
    bodies = "".join(f"    void {(*more, 'of')[0]}({given}) {{\n        pay();\n        note({word});\n    }}\n"
                     for given, word, *more in methods)
    return f"class P {{\n    void pay() {{}}\n{bodies}}}\n"


CENTS, TEXT, LONG, DATE = ("int cents", "1"), ("String text", "2"), ("long cents", "1"), ("Date day", "3")


def seen(text: str, typed: bool = True, only: str = "") -> dict:
    """What a map finds in `text`; not `typed`: the names without types, so several methods share one place."""
    definitions = [d.symbol for d in parse_code(FILE, text, "java").definitions if d.symbol.kind == "function"]
    places: dict[str, CodePlace] = {}
    for one in definitions:
        if only and only not in one.qualname:
            continue
        name = one.qualname if typed else without_types(one.qualname)
        places.setdefault(name, CodePlace("web", FILE, name, one.line, one.line_end))
    pay = next((p for n, p in places.items() if without_types(n) == "P.pay"),
               CodePlace("web", FILE, "P.pay()" if typed else "P.pay", 2, 2))
    calls = tuple(MapCall("calls", p, pay, p.line + 1, p.line + 1, "pay") for p in places.values() if p.qualname != pay.qualname)
    return {"defined": {("web", FILE): tuple(places.values())}, "calls": calls}


def node(name: str) -> str:
    return f"fn.web/{FILE}::{name}"


@unittest.skipUnless(HAS_PARSERS, "no Java parser")
class JavaRows(unittest.TestCase):
    @command_scope()
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.web, self.kb, self.dumps = root / "web", root / "kb", str(root / "kb" / "dumps")
        self.web.mkdir()
        git(self.web, "init", "-b", "main")
        self.fs, self.clock = LocalFS(ROOT), FixedClock(EARLY)
        self.codec = WikiCodec(clock=self.clock)
        init_kb(self.fs, TomlPackLoader(), self.codec, self.clock, kb_dir=str(self.kb), pack_rel="packs/code-repo",
                pack_abs=str(ROOT / "packs" / "code-repo"))
        source = {"name": "web", "kind": "code", "location": "../web", "main_branch": "main", "settings_json": "{}"}
        done = record_row(self.codec, self.dumps, PACK, faults_of, "source", source, None)
        self.assertTrue(done.ok, done.error)

    @command_scope()
    def write(self, text: str, typed: bool = True, only: str = ""):
        at = self.web / FILE
        if not at.is_file() or at.read_text() != text:
            commit(self.web, {FILE: text})
        found = seen(text, typed, only)
        index = SourceIndex("web", git(self.web, "rev-parse", "HEAD"), {"tree": "1"}, {"calls": "full"}, called=frozenset({FILE}))
        done = write_map(self.fs, self.codec, PACK, faults_of, make_vcs_by_kind()["code"], make_evidence_adapters(self.kb)["code"],
                         CodeMap((index,), **found), kb_dir=str(self.kb), dump_dir=self.dumps)
        self.assertTrue(done.ok, done.errors)
        self.assertEqual(done.refused, ())
        return done

    def approve(self, name: str) -> None:
        key = f"node:{node(name)}"
        done = add_review_verdict(self.codec, self.clock, self.dumps, PACK, faults_of, row_key=key, expected_sha256=sha_of(self.dumps, key), verdict="pass", reason="read it")
        self.assertTrue(done.ok, done.error)
        done = promote_row(self.codec, self.dumps, PACK, faults_of, key)
        self.assertTrue(done.ok, done.error)

    def grade(self, name: str) -> str | None:
        row = read_rows(self.codec, self.dumps).get("node", (node(name),))
        return row["confidence"] if row else None

    def made(self, name: str) -> str:
        state = whole_state(self.codec, self.dumps)
        return times_of(state.rows, state.times)[f"node:{node(name)}"]["created_at"][:10]

    def later(self) -> None:
        self.clock.set(LATE)

    def test_a_name_that_only_got_its_types_keeps_its_confirmation(self) -> None:
        self.write(java(CENTS), typed=False)
        self.approve("P.of")
        self.later()
        done = self.write(java(CENTS))
        self.assertEqual((self.grade("P.of"), self.grade("P.of(int)"), self.made("P.of(int)")), (None, "confirmed", "2026-12-01"))
        self.assertIn(node("P.of"), done.renamed)
        self.assertEqual(done.unclear, ())

    def test_a_row_of_two_methods_goes_to_the_cited_one_and_its_review_does_not_count(self) -> None:
        both = java(CENTS, TEXT)
        self.write(both, typed=False, only="String")
        self.approve("P.of")
        self.later()
        self.write(both)
        self.assertEqual((self.made("P.of(String)"), self.made("P.of(int)")), ("2026-12-01", "2026-12-09"))
        self.assertNotEqual(self.grade("P.of(String)"), "confirmed")
        review = latest_verdicts(read_rows(self.codec, self.dumps))
        self.assertNotIn(f"node:{node('P.of(String)')}", {k for k, v in review.items() if self._counts(k, v)})
        self.assertTrue([r for r in read_rows(self.codec, self.dumps).table("review") if r["row_key"] == f"node:{node('P.of(String)')}"])

    def _counts(self, key: str, review: dict) -> bool:
        from gungye_wiki.domain.row_hash import compute_row_sha256
        rows = read_rows(self.codec, self.dumps)
        table, _, name = key.partition(":")
        cited = [e for e in rows.table("evidence") if e["row_key"] == key]
        return compute_row_sha256(table, rows.get(table, (name,)), cited) == review["row_sha256"]

    def beside(self, name: str, other: str) -> None:
        """The row of `name` once more, under the name `other`."""
        rows = read_rows(self.codec, self.dumps)
        row = rows.get("node", (node(name),))
        words = {k: row[k].replace(name, other) for k in ("label", "summary", "attrs_json")}
        rows.upsert("node", {**row, **words, "id": node(other), "confidence": "tool-checked"})
        cited = next(e for e in rows.table("evidence") if e["row_key"] == f"node:{node(name)}")
        where = cited["locator_json"].replace(name, other)
        rows.upsert("evidence", {**cited, "row_key": f"node:{node(other)}", "locator_json": where})
        write_rows(self.codec, self.dumps, rows)

    def test_what_was_refuted_with_types_is_not_covered_by_a_confirmation_without(self) -> None:
        self.write(java(CENTS), typed=False)
        self.beside("P.of", "P.of(int)")
        self.approve("P.of")
        key = f"node:{node('P.of(int)')}"
        done = add_review_verdict(self.codec, self.clock, self.dumps, PACK, faults_of, row_key=key, verdict="refuted", reason="read it")
        self.assertTrue(done.ok, done.error)
        self.write(java(CENTS))
        rows = read_rows(self.codec, self.dumps)
        self.assertIsNone(self.grade("P.of"))
        self.assertEqual(latest_verdicts(rows)[key]["verdict"], "refuted")
        self.assertEqual([(r["round"], r["verdict"]) for r in rows.table("review") if r["row_key"] == key], [(1, "pass"), (2, "refuted")])

    def test_a_row_without_types_stays_when_no_line_tells_which_method_it_is(self) -> None:
        self.write(java(CENTS), typed=False)
        self.approve("P.of")
        done = self.write(java(LONG, DATE))
        self.assertIsNotNone(self.grade("P.of"))
        self.assertIn("P.of can be each of 2 functions, it stays as it is", done.unclear[0])

    def test_one_changed_parameter_is_the_same_function_to_be_confirmed_again(self) -> None:
        self.write(java(CENTS, TEXT))
        self.approve("P.of(int)")
        self.later()
        self.write(java(LONG, TEXT))
        self.assertEqual((self.grade("P.of(int)"), self.made("P.of(long)")), (None, "2026-12-01"))
        self.assertNotEqual(self.grade("P.of(long)"), "confirmed")

    def test_two_that_changed_are_not_guessed(self) -> None:
        self.write(java(CENTS, TEXT))
        self.later()
        done = self.write(java(("long cents", "4"), DATE))
        self.assertEqual((self.made("P.of(long)"), self.made("P.of(Date)")), ("2026-12-09", "2026-12-09"))
        self.assertEqual(done.renamed, {})
        self.assertEqual(len(done.unclear), 1)
        self.assertIn("2 functions `P.of` are gone and 2 are new", done.unclear[0])
        self.assertIn(node("P.of(int)"), done.unclear[0])

    def test_a_function_with_a_new_name_stays_its_row_and_is_to_be_confirmed_again(self) -> None:
        self.write(java(CENTS))
        self.approve("P.of(int)")
        self.later()
        renamed = java((*CENTS, "from"))
        done = self.write(renamed)
        self.assertEqual((self.grade("P.of(int)"), self.made("P.from(int)")), (None, "2026-12-01"))
        self.assertNotEqual(self.grade("P.from(int)"), "confirmed")
        self.assertEqual(done.again, {node("P.of(int)"): node("P.from(int)")})
        before = {f.name: f.read_bytes() for f in Path(self.dumps).rglob("*") if f.is_file()}
        self.assertEqual(self.write(renamed).renamed, {})
        self.assertEqual({f.name: f.read_bytes() for f in Path(self.dumps).rglob("*") if f.is_file()}, before)

    def test_a_new_name_with_a_new_body_is_not_linked(self) -> None:
        self.write(java(CENTS))
        self.later()
        done = self.write(java(("int cents", "5", "from")))
        self.assertEqual((done.renamed, self.made("P.from(int)")), ({}, "2026-12-09"))
        self.assertEqual(done.unclear, ("in web:src/P.java, functions gone: 1, new: 1; none of them are linked",))

    def test_a_body_that_two_have_tells_nothing(self) -> None:
        self.write(java(CENTS, ("String text", "1")))
        self.later()
        done = self.write(java((*CENTS, "from"), ("String text", "1")))
        self.assertEqual(done.renamed, {})
        self.assertEqual(len(done.unclear), 1)

    def test_a_short_body_tells_nothing(self) -> None:
        short = "class P {\n    void pay() {}\n    void of(int a) {\n        pay();\n    }\n}\n"
        self.write(short)
        self.later()
        self.assertEqual(self.write(short.replace(" of(", " from(")).renamed, {})

    def test_mapped_again_nothing_changes(self) -> None:
        self.write(java(CENTS, TEXT), typed=False)
        self.write(java(CENTS, TEXT))
        before = {f.name: f.read_bytes() for f in Path(self.dumps).rglob("*") if f.is_file()}
        done = self.write(java(CENTS, TEXT))
        self.assertEqual(done.renamed, {})
        self.assertEqual({f.name: f.read_bytes() for f in Path(self.dumps).rglob("*") if f.is_file()}, before)


@unittest.skipUnless(HAS_PARSERS, "no Java parser")
class CallsWithoutAServer(unittest.TestCase):
    def refs(self, source: str) -> dict[tuple[str, str], object]:
        facts = JavaCallReader().read("web", {FILE: source})[0]
        return {(r.from_qualname, r.name): r for r in facts.refs}

    def test_the_one_method_of_a_name_is_the_target_and_several_are_named(self) -> None:
        refs = self.refs('class P {\n  void one(int a) {}\n  void of(int a) {}\n  void of(String a) { this.of("x"); one(1); }\n}\n')
        self.assertEqual(refs["P.of(String)", "one"].target, (FILE, "P.one(int)"))
        call = refs["P.of(String)", "of"]
        self.assertIsNone(call.target)
        self.assertEqual(call.among, ((FILE, "P.of(String)"), (FILE, "P.of(int)")))

    def test_a_call_on_a_value_names_every_method_of_its_class(self) -> None:
        refs = self.refs("class P {\n  void of(int a) {}\n  void of(String a) {}\n  void run(P p) { p.of(1); }\n}\n")
        self.assertEqual(refs["P.run(P)", "of"].among, ((FILE, "P.of(String)"), (FILE, "P.of(int)")))


class ReadersThatKnowNoTypes(unittest.TestCase):
    def test_the_line_tells_which_method_was_read_and_else_it_is_said(self) -> None:
        defined = (CodePlace("web", FILE, "P.of(int)", 2, 4), CodePlace("web", FILE, "P.of(String)", 5, 7))
        draft = SimpleNamespace(defined={("web", FILE): defined}, unplaced=set())
        self.assertEqual(_Translator._definition(draft, "web", FILE, "P.of", (5, 7)).qualname, "P.of(String)")
        self.assertEqual(_Translator._definition(draft, "web", FILE, "P.of", (2, 4)).qualname, "P.of(int)")
        self.assertIsNone(_Translator._definition(draft, "web", FILE, "P.of", (9, 9)))
        self.assertIn("P.of", next(iter(draft.unplaced)))


class MovedLines(unittest.TestCase):
    def test_a_method_with_types_in_its_locator_is_found_where_it_moved(self) -> None:
        from gungye_wiki.adapters.evidence.code_adapter import _encloses
        self.assertTrue(_encloses(without_types("P.of(int)"), ("P", "of")))


if __name__ == "__main__":
    unittest.main()
