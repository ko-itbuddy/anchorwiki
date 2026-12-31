"""Tests ensuring every check fails on empty input."""

from __future__ import annotations

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, faults_of  # noqa: E402
from gungye_wiki.application.check_uc import missing_inputs, run_checks  # noqa: E402
from gungye_wiki.domain.checks import no_isa_cycles  # noqa: E402
from gungye_wiki.domain.pack_schema import TermRuleSpec  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402


class TestCheckEmpty(unittest.TestCase):
    def test_missing_pack_and_empty_kb_fail_c1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fs = LocalFS(ROOT)
            results = run_checks(
                fs=fs,
                codec=WikiCodec(),
                store=None,
                pack=None,
                check_rows=faults_of,
                kb_dir=tmp,
                dump_dir=str(Path(tmp) / "dumps"),
            )
            self.assertEqual(len(results), 1)
            self.assertFalse(results[0].ok)
            self.assertEqual(results[0].name, "C1_pack_valid")
            self.assertIn("empty input", results[0].detail)

    def test_each_check_fails_on_empty_dump(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
            dump_dir = Path(tmp) / "dumps"
            dump_dir.mkdir()
            fs = LocalFS(ROOT)
            results = run_checks(
                fs=fs,
                codec=WikiCodec(),
                store=SqliteStore(str(Path(tmp) / "kb.db")),
                pack=pack,
                check_rows=faults_of,
                kb_dir=tmp,
                dump_dir=str(dump_dir),
                evidence_adapters={},
                projections=[],
                enable_evidence_checks=True,
                enable_review_checks=True,
                enable_projection_check=True,
            )
            by_name = {r.name: r for r in results}
            for must_fail in (
                "C3_inputs_present",
                "C4_store_fresh",
                "C5_rows_match_pack",
                "C6_referential_integrity",
                "C7_evidence_current",
                "C8_evidence_servable",
                "C9_confirmed_reviewed",
                "C10_no_isa_cycles",
                "C11_projection_current",
                "C12_dump_format",
            ):
                self.assertIn(must_fail, by_name)
                self.assertFalse(by_name[must_fail].ok, msg=f"{must_fail} must fail on empty input")
                self.assertIn("empty input", by_name[must_fail].detail)

            # New-KB empty failures explain that they are expected and name the clearing step.
            self.assertIn("expected on a new KB", by_name["C3_inputs_present"].detail)
            self.assertIn("add_source.py", by_name["C3_inputs_present"].detail)
            self.assertIn("update.py", by_name["C3_inputs_present"].detail)
            self.assertIn("expected on a new KB", by_name["C7_evidence_current"].detail)
            self.assertIn("record.py", by_name["C7_evidence_current"].detail)
            self.assertIn("expected on a new KB", by_name["C8_evidence_servable"].detail)
            self.assertIn("expected on a new KB", by_name["C9_confirmed_reviewed"].detail)
            self.assertIn("promote.py", by_name["C9_confirmed_reviewed"].detail)
            self.assertIn("expected on a new KB", by_name["C10_no_isa_cycles"].detail)
            self.assertIn("concept_rel", by_name["C10_no_isa_cycles"].detail)


class TestWhatTheSourcesShouldGive(unittest.TestCase):
    """C3 asks of a KB what its registered sources can give, and nothing else."""

    def rows(self, sources: dict[str, str], chunks: tuple[str, ...] = (), facts: bool = False) -> Rows:
        rows = Rows.empty()
        rows.set_table("source", [{"name": n, "kind": k, "location": n, "main_branch": "main", "settings_json": "{}"} for n, k in sources.items()])
        rows.set_table("chunk", [{"chunk_id": f"c.{n}", "source": n, "locator_json": "{}", "anchor_json": "{}", "parent_id": None, "text": "x"} for n in chunks])
        if facts:
            rows.set_table("node", [{"id": "n", "type": "function", "label": "refund_days", "summary": "", "attrs_json": "{}", "origin": "extract",
                                     "confidence": "heuristic"}])
            rows.set_table("evidence", [{"row_key": "node:n", "seq": 1, "kind": "code", "source": "a", "locator_json": "{}", "anchor_json": "{}"}])
        return rows

    def test_only_what_is_registered_is_expected(self) -> None:
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        code, docs, both = {"a": "code"}, {"d": "doc"}, {"a": "code", "d": "minutes"}
        for given, missing in (
            (self.rows({}), ["sources=0"]),
            (self.rows({}, facts=True), ["sources=0"]),  # rows alone are no source
            (self.rows(code, facts=True), []),  # code alone: no word about chunks
            (self.rows(code), ["nodes=0 from a"]),
            (self.rows(docs, ("d",)), []),  # nothing is recorded yet, and nothing is missing
            (self.rows(docs), ["chunks=0 from d"]),
            (self.rows(both, facts=True), ["chunks=0 from d"]),
            (self.rows(both, ("d",)), ["nodes=0 from a"]),
            (self.rows({"d": "doc", "e": "note"}, ("d",)), ["chunks=0 from e"]),
            (self.rows(both, ("d",), facts=True), []),
        ):
            with self.subTest(missing=missing, sources=given.table("source")):
                self.assertEqual(missing_inputs(given, pack, 1), missing)
        self.assertEqual(missing_inputs(self.rows(docs), pack, 0, {"d"}), [])  # not reached: C7 and the fetch say so
        self.assertEqual(missing_inputs(self.rows(code, facts=True), pack, 0), ["term_rules=0"])
        others = replace(pack, term_rules=[TermRuleSpec("title_words", ("ticket",)), TermRuleSpec("field_value", ("ticket",), "ticket_key")])
        self.assertEqual(missing_inputs(self.rows(code, facts=True), others, 0), [])  # no rule of the pack is for a type that is there


class TestIsaCycles(unittest.TestCase):
    def of(self, *pairs: tuple[str, str]) -> str:
        found = no_isa_cycles(Rows({"concept_rel": [{"src": src, "dst": dst, "rel": "isA", "evidence": [], "confidence": "heuristic"} for src, dst in pairs]}))
        return "" if found.ok else found.detail

    def test_a_cycle_is_named_in_the_direction_of_its_rows(self) -> None:
        self.assertEqual(self.of(("c", "a"), ("a", "b"), ("b", "c"), ("x", "a")), "cycle: b -> c -> a -> b")
        self.assertEqual(self.of(("a", "a")), "cycle: a -> a")
        self.assertEqual(self.of(("a", "b"), ("a", "c"), ("b", "c")), "")

    def test_a_chain_longer_than_python_recurses(self) -> None:
        chain = [(f"n{i}", f"n{i + 1}") for i in range(1500)]
        self.assertEqual(self.of(*chain), "")
        self.assertIn("n1500 -> n0", self.of(*chain, ("n1500", "n0")))


if __name__ == "__main__":
    unittest.main()
