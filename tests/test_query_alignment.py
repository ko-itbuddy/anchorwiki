"""Tests for logical-form query operators and Korean term alignment."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from tests.asking import decisions_in  # noqa: E402
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from tests.living_codec import WikiCodec, example_rows  # noqa: E402
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, faults_of  # noqa: E402
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.adapters.vcs.none_vcs import NoneVersionControl  # noqa: E402
from gungye_wiki.adapters.vcs.git_facts import command_scope  # noqa: E402
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.application.fetch_uc import fetch_sources  # noqa: E402
from gungye_wiki.application.query_uc import execute_query  # noqa: E402
from gungye_wiki.domain.alignment import expand, strip_korean_particle, tokenize_question, words_to_tell  # noqa: E402
from gungye_wiki.domain.logical_form import parse_plan  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.ports.protocols import EvidenceAdapter, VersionControl  # noqa: E402
from gungye_wiki.ports.rows import Why  # noqa: E402
from scripts import answer, query  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from tests.test_which_kb import _Settings, run  # noqa: E402

execute_query = command_scope()(execute_query)  # as every command runs: git is asked once for each file


def _shop_kb_copy(case: unittest.TestCase) -> tuple[Path, SqliteStore, dict]:
    """Temporary copy of the shop KB with its own build and fetch record."""
    fs = LocalFS(ROOT)
    clock = FixedClock(datetime.now(timezone.utc))
    pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
    codec = WikiCodec(pack=pack)  # one for all steps, so it still has the texts when the store is built
    # The example lives in this repository: read the local checkout, no network.
    git = GitVersionControl(is_kb_repo=lambda root: Path(root).resolve() == ROOT)
    original = ROOT / "examples" / "shop" / "kb"
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    kb_dir = Path(tmp.name) / "kb"
    shutil.copytree(original, kb_dir, ignore=shutil.ignore_patterns("kb.db*", ".state"))
    dump_dir = str(kb_dir / "dumps")
    rows = example_rows("shop")  # with its texts, as this computer has them after a question
    sources = [dict(s, location=str((original / s["location"]).resolve())) for s in rows.table("source")]
    rows.set_table("source", sources)
    codec.write(dump_dir, rows)
    vcs_map: dict[str, VersionControl] = {"code": git, "doc": NoneVersionControl(), "none": NoneVersionControl()}
    fetched = fetch_sources(fs, codec, clock, vcs_map, kb_dir=str(kb_dir), dump_dir=dump_dir)
    case.assertTrue(fetched.ok, fetched.errors)
    store = SqliteStore(str(kb_dir / "kb.db"))
    built = build_kb(codec, store, clock, dump_dir, pack)
    case.assertTrue(built.ok, built.errors)
    return kb_dir, store, {"code": CodeEvidenceAdapter(vcs=git), "doc": DocEvidenceAdapter()}


class TestQueryAlignment(unittest.TestCase):
    def test_korean_particle_stripping(self) -> None:
        self.assertEqual(strip_korean_particle("환불은"), "환불")
        self.assertEqual(strip_korean_particle("결제를"), "결제")
        self.assertEqual(strip_korean_particle("기간에서"), "기간")
        self.assertEqual(strip_korean_particle("쿠폰으로"), "쿠폰")
        # Short 1-char stems should not strip blindly.
        self.assertEqual(strip_korean_particle("원은"), "원은")

    def test_term_alignment_expands_synonym_and_isa(self) -> None:
        rows = Rows.empty()
        rows.upsert("concept", {"key": "refund", "phrase": "refund", "confidence": "heuristic"})
        rows.upsert("concept", {"key": "partial_refund", "phrase": "partial refund", "confidence": "heuristic"})
        rows.upsert("concept", {"key": "money_back", "phrase": "money back", "confidence": "heuristic"})
        rows.upsert("term", {"term": "환불", "concept": "refund", "origin": "owner", "evidence": "", "confidence": "heuristic"})
        rows.upsert("concept_rel", {"src": "partial_refund", "rel": "isA", "dst": "refund", "evidence": "", "confidence": "heuristic"})
        rows.upsert("concept_rel", {"src": "refund", "rel": "synonym", "dst": "money_back", "evidence": "", "confidence": "heuristic"})

        expanded = expand("환불은 어떻게?", rows).added
        self.assertIn("refund", expanded)
        self.assertIn("partial", expanded)
        self.assertIn("money", expanded)

        plain = tokenize_question("환불은 어떻게?")
        self.assertNotIn("partial", plain)

    def test_plan_rejects_unknown_op_var_and_budget(self) -> None:
        with self.assertRaises(ValueError):
            parse_plan({"question": "q", "steps": [{"op": "Magic", "args": {}, "out": "s1"}]})
        with self.assertRaises(ValueError):
            parse_plan({"question": "q", "steps": [{"op": "Expand", "args": {"var": "missing", "depth": 1}, "out": "s1"}]})
        with self.assertRaises(ValueError):
            parse_plan({"question": "q", "steps": [{"op": "Seed", "args": {"text": "x"}, "out": "s1"}, {"op": "Expand", "args": {"var": "s1", "depth": 3}, "out": "s2"}]})
        too_many = [{"op": "Seed", "args": {"text": "x"}, "out": f"s{i}"} for i in range(13)]
        with self.assertRaises(ValueError):
            parse_plan({"question": "q", "steps": too_many}, max_steps=12)

    def test_query_all_operators_and_stale_exit_codes(self) -> None:
        kb_dir, store, adapters = _shop_kb_copy(self)
        fs = LocalFS(ROOT)
        codec = WikiCodec()
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))

        plan = parse_plan(
            {
                "question": "환불 가능 기간은 어디서 검사해?",
                "steps": [
                    {"op": "Seed", "args": {"text": "환불 가능 기간은 어디서 검사해?", "limit": 8}, "out": "s1"},
                    {"op": "Filter", "args": {"var": "s1", "field": "type", "op": "==", "value": "function"}, "out": "fns"},
                    {"op": "Expand", "args": {"var": "fns", "dir": "both", "depth": 2}, "out": "g"},
                    {"op": "Path", "args": {"a": "fns", "b": "g", "max": 4}, "out": "p"},
                    {"op": "Sort", "args": {"var": "fns", "field": "label"}, "out": "sorted"},
                    {"op": "Count", "args": {"var": "fns", "by": "type"}, "out": "cnt"},
                    {"op": "Chunks", "args": {"var": "fns"}, "out": "chk"},
                    {"op": "Source", "args": {"var": "fns", "context": 3}, "out": "src"},
                    {"op": "Drift", "args": {"var": "fns"}, "out": "dr"},
                    {"op": "Output", "args": {"vars": ["sorted", "cnt", "p", "chk", "src", "dr"]}, "out": "out"},
                ],
            }
        )
        res = execute_query(
            decisions=decisions_in(store, pack),
            fs=fs,
            codec=codec,
            store=store,
            clock=FixedClock(datetime.now(timezone.utc)),
            pack=pack,
            evidence_adapters=adapters,
            kb_dir=str(kb_dir),
            dump_dir=str(kb_dir / "dumps"),
            plan=plan,
        )
        self.assertTrue(res.ok, res.errors)
        self.assertTrue(any("refunds.py:" in c for c in res.citations), res.citations)

        # Stale fetch clock (+2 hours) returns exit code 4 when Source/Drift step runs.
        future_clock = FixedClock(datetime.now(timezone.utc) + timedelta(hours=2))
        stale_res = execute_query(
            decisions=decisions_in(store, pack),
            fs=fs,
            codec=codec,
            store=store,
            clock=future_clock,
            pack=pack,
            evidence_adapters=adapters,
            kb_dir=str(kb_dir),
            dump_dir=str(kb_dir / "dumps"),
            plan=plan,
        )
        self.assertFalse(stale_res.ok)
        self.assertEqual(stale_res.exit_code, 4)

    def test_path_accepts_literal_node_ids_and_default_source_includes_confirmed(self) -> None:
        kb_dir, store, adapters = _shop_kb_copy(self)
        fs = LocalFS(ROOT)
        codec = WikiCodec()
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))

        # Literal node IDs directly in Path (no intermediate Seed needed for endpoints).
        path_plan = parse_plan(
            {
                "question": "refund path",
                "steps": [
                    {
                        "op": "Path",
                        "args": {
                            "a": "fn.shop-code/refunds.py::check_refund_window",
                            "b": "rule.refund_window",
                            "max": 4,
                        },
                        "out": "p",
                    },
                    {"op": "Output", "args": {"vars": ["p"]}, "out": "out"},
                ],
            }
        )
        pres = execute_query(
            decisions=decisions_in(store, pack),
            fs=fs,
            codec=codec,
            store=store,
            clock=FixedClock(datetime.now(timezone.utc)),
            pack=pack,
            evidence_adapters=adapters,
            kb_dir=str(kb_dir),
            dump_dir=str(kb_dir / "dumps"),
            plan=path_plan,
        )
        self.assertTrue(pres.ok, pres.errors)
        edges = pres.bundle["p"]["items"]
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0]["rel"], "implements")

        # Default plan surfaces confirmed fn.shop-code/refunds.py::check_refund_window inside top-5 Source excerpts.
        dres = execute_query(
            decisions=decisions_in(store, pack),
            fs=fs,
            codec=codec,
            store=store,
            clock=FixedClock(datetime.now(timezone.utc)),
            pack=pack,
            evidence_adapters=adapters,
            kb_dir=str(kb_dir),
            dump_dir=str(kb_dir / "dumps"),
            question="환불 가능 기간은 어디서 검사해?",
        )
        self.assertTrue(dres.ok, dres.errors)
        src_items = dres.bundle["s4"]["items"]
        self.assertTrue(
            any(s["id"] == "fn.shop-code/refunds.py::check_refund_window" for s in src_items),
            src_items,
        )

    def test_docs_only_kb_without_nodes_returns_matching_chunks_on_default_plan(self) -> None:
        from gungye_wiki.application.gateway import init_kb, record_row
        from gungye_wiki.application.ingest_uc import ingest_sources

        fs = LocalFS(ROOT)
        loader = TomlPackLoader()
        codec = WikiCodec()
        clock = FixedClock(datetime.now(timezone.utc))
        pack_path = ROOT / "packs" / "code-repo"
        pack = loader.load(str(pack_path))
        vcs_map: dict[str, VersionControl] = {"doc": NoneVersionControl(), "none": NoneVersionControl()}
        adapters: dict[str, EvidenceAdapter] = {"doc": DocEvidenceAdapter()}

        with tempfile.TemporaryDirectory() as tmp:
            kb_dir = Path(tmp) / "kb"
            dump_dir = str(kb_dir / "dumps")
            init_kb(
                fs,
                loader,
                codec,
                clock,
                kb_dir=str(kb_dir),
                pack_rel="packs/code-repo",
                pack_abs=str(pack_path),
            )
            docs_loc = str((ROOT / "examples" / "shop" / "docs").resolve())
            res_src = record_row(
                codec,
        dump_dir,
                pack, faults_of,
                "source",
                {
                    "name": "docs-only",
                    "kind": "doc",
                    "location": docs_loc,
                    "main_branch": None,
                    "settings_json": "{}",
                },
            )
            self.assertTrue(res_src.ok, res_src.error)
            fres = fetch_sources(fs, codec, clock, vcs_map, kb_dir=str(kb_dir), dump_dir=dump_dir)
            self.assertTrue(fres.ok, fres.errors)
            ires = ingest_sources(
                fs, codec, pack, vcs_map, adapters, kb_dir=str(kb_dir), dump_dir=dump_dir
            )
            self.assertTrue(ires.ok, ires.errors)
            self.assertGreater(ires.chunks_written, 0)
            # Confirm zero nodes in this docs-only KB.
            self.assertEqual(codec.read(dump_dir).table("node"), [])

            for store_name, store in (
                ("sqlite", SqliteStore(str(kb_dir / "kb.db"))),
            ):
                with self.subTest(store=store_name):
                    bres = build_kb(codec, store, clock, dump_dir, pack)
                    self.assertTrue(bres.ok, bres.errors)
                    qres = execute_query(
                        decisions=decisions_in(store, pack),
                        fs=fs,
                        codec=codec,
                        store=store,
                        clock=clock,
                        pack=pack,
                        evidence_adapters=adapters,
                        kb_dir=str(kb_dir),
                        dump_dir=dump_dir,
                        question="환불은 결제 후 며칠 이내야?",
                    )
                    self.assertTrue(qres.ok, qres.errors)
                    self.assertGreater(len(qres.bundle["s3"]["items"]), 0)
                    self.assertGreater(len(qres.bundle["s4"]["items"]), 0)
                    self.assertTrue(
                        any("refund-policy.md" in c for c in qres.citations),
                        qres.citations,
                    )
                    self.assertIn("refund-policy.md", qres.rendered_text)


class TestQueryJSONPagination(_Settings):
    def _kb_with_decisions(self, count: int) -> Path:
        kb = self.kb("kb")
        ctx = load_kb_context(str(kb), sources="skip")
        with ctx.codec.change(str(ctx.dump_dir)) as unit:
            rows = unit.everything()
            for index in range(count):
                rows.upsert("node", {"id": f"decision.refund-{index:03}", "type": "decision",
                                     "label": f"Refund {index:03}", "summary": "Refund policy",
                                     "attrs_json": "{}", "origin": "agent", "confidence": "heuristic"})
            rows.upsert("former_name", {"name": "decision.before-migration", "node": "decision.refund-000"})
            unit.become(rows, of=unit.mark())
            self.assertFalse(unit.keep(Why()))
        return kb

    def test_json_plan_without_page_flags(self) -> None:
        kb = self._kb_with_decisions(30)
        plan = self.top / "plan.json"
        plan.write_text(json.dumps({"question": "refund", "steps": [
            {"op": "Seed", "args": {"text": "refund", "limit": 30}, "out": "seed"},
            {"op": "Output", "args": {"vars": ["seed"]}, "out": "out"},
        ]}), encoding="utf-8")
        base = ("--kb", str(kb), "--offline", "--plan", str(plan))
        packet = json.loads(self.ok(query, *base, "--json"))
        direct = json.loads(self.ok(answer, *base, "--format", "json"))
        self.assertEqual(packet["facts"], direct["facts"])
        self.assertEqual(packet.get("filter"), direct.get("filter"))
        self.assertEqual(len(packet["facts"]), 30)
        for flag, value in (("--sort", "created"), ("--limit", "1"), ("--after", "decision.refund-000")):
            with self.subTest(flag=flag):
                code, out, err = run(query, *base, "--json", flag, value)
                self.assertEqual(code, 2, out + err)
                self.assertIn("work without --plan", err)

    def test_former_id_cursor_in_text_and_json(self) -> None:
        kb = self._kb_with_decisions(2)
        base = ("--kb", str(kb), "--offline", "--type", "decision", "--sort", "created", "--limit", "1")
        for flags in ((), ("--json",)):
            with self.subTest(flags=flags):
                code, out, err = run(query, *base, "--after", "decision.before-migration", *flags)
                self.assertEqual(code, 0, out + err)
                self.assertIn("is called decision.refund-000 now", err)
                if flags:
                    self.assertEqual([item["id"] for item in json.loads(out)["facts"]], ["decision.refund-001"])
                else:
                    self.assertIn("decision.refund-001", out)
                    self.assertNotIn("decision.refund-000", out)

    def test_filtered_listing_reports_matches_through_last_page(self) -> None:
        kb = self._kb_with_decisions(8)
        base = ("--kb", str(kb), "--offline", "--json", "--type", "decision", "--limit", "3")
        packet = json.loads(self.ok(query, *base))
        self.assertTrue(packet["filter"][0]["next"])
        seen: set[str] = set()
        while True:
            page = packet["filter"][0]
            self.assertEqual(page["matched"], 8)
            ids = {fact["id"] for fact in packet["facts"]}
            self.assertTrue(ids)
            self.assertTrue(seen.isdisjoint(ids))
            seen.update(ids)
            if not (cursor := page.get("next")):
                break
            packet = json.loads(self.ok(query, *base, "--after", cursor))
        self.assertEqual(len(seen), 8)


class WordsToTellTest(unittest.TestCase):
    """The words that are named when they stand nowhere: short nouns too, but no verb and no short word with a particle."""

    def test_short_nouns_are_told_and_verbs_are_not(self) -> None:
        told = words_to_tell("쿠폰을 빼는 곳에서 마일리지 적립은 어떻게 되돌려지는지 알려줘")
        self.assertIn("적립", told)
        for word in ("빼는", "곳에", "어떻게"):
            self.assertNotIn(word, told)
        self.assertEqual(words_to_tell("where is the total"), [])


if __name__ == "__main__":
    unittest.main()
