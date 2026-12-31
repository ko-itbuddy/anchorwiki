"""Tests for cross-pack top-level category filters (--category/--only), exclude filters, multi-KB skipping, and --quick/--global."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - isolated test settings
from asking import decisions_in  # noqa: E402
from gungye_wiki.adapters.clock import SystemClock  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.bigram import match_expr  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.application.findings import Found, Made  # noqa: E402
from gungye_wiki.application.query_uc import execute_query  # noqa: E402
from gungye_wiki.application.view_uc import CheckedView  # noqa: E402
from gungye_wiki.application.wide_uc import search_wide  # noqa: E402
from gungye_wiki.application.words_first_uc import search_words  # noqa: E402
from gungye_wiki.domain.filters import FilterError, read_where  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.pack_merge import merge_packs  # noqa: E402
from gungye_wiki.domain.pack_schema import CATEGORIES, lint_pack  # noqa: E402
from scripts import _filters, answer, query  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402


class TestPackCategories(unittest.TestCase):
    def test_all_shipped_packs_lint_and_assign_categories(self) -> None:
        loader = TomlPackLoader()
        pack_dirs = sorted(p for p in (ROOT / "packs").iterdir() if (p / "pack.toml").is_file())
        self.assertGreaterEqual(len(pack_dirs), 7)
        packs = {}
        for pdir in pack_dirs:
            pack = loader.load(str(pdir))
            self.assertEqual(lint_pack(pack), [], f"{pdir.name}: lint failed")
            for tkey, spec in pack.node_types.items():
                if tkey.startswith("ext."):
                    continue
                self.assertIn(spec.category, CATEGORIES, f"{pdir.name}.{tkey} missing/invalid category")
            packs[pdir.name] = pack
        # work-log uses writer="tool" on decision/option by design; all other 6 packs merge without clashes.
        merged = merge_packs([p for name, p in packs.items() if name != "work-log"], loader.catalogue())
        self.assertIn("function", merged.types_in_categories(["code"]))
        self.assertIn("table", merged.types_in_categories(["db"]))
        self.assertIn("page", merged.types_in_categories(["doc"]))
        self.assertIn("screen", merged.types_in_categories(["design"]))
        self.assertIn("ticket", merged.types_in_categories(["ticket"]))
        self.assertIn("decision", merged.types_in_categories(["decision"]))
        self.assertIn("lesson", packs["work-log"].types_in_categories(["log"]))


class TestCategoryAndExcludeFiltering(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        self.rows = Rows()
        self.rows.upsert("source", {"name": "repo", "kind": "code", "location": "repo", "main_branch": None, "settings_json": "{}"})
        self.rows.upsert("source", {"name": "docs", "kind": "doc", "location": "docs", "main_branch": None, "settings_json": "{}"})
        self.rows.upsert("source", {"name": "notes", "kind": "doc", "location": "notes", "main_branch": None, "settings_json": "{}"})
        self._add_node("fn.pay", "function", "pay widget", "handles payment widget", "repo", {"path": "pay.py", "symbol": "pay"})
        self._add_node("tbl.orders", "table", "orders widget", "stores order widget rows", "repo", {"database": "app", "schema": "public"})
        self._add_node("pol.refund", "policy_rule", "refund widget", "refund widget rule", "docs", {"doc_id": "refund.md"})
        self._add_node("dec.mode", "decision", "widget mode", "mode decision for widget", "notes", {"state": "open", "question": "q", "owner": "o", "default": "none"})
        self.rows.upsert("chunk", {"chunk_id": "c_notes", "source": "notes", "locator_json": json.dumps({"doc_id": "notes.md"}), "anchor_json": "{}", "parent_id": None, "text": "widget notes passage"})
        self.rows.upsert("chunk", {"chunk_id": "c_docs", "source": "docs", "locator_json": json.dumps({"doc_id": "refund.md"}), "anchor_json": "{}", "parent_id": None, "text": "widget doc note"})
        self.store = SqliteStore(str(self.folder / "index.sqlite"))
        self.store.rebuild(self.rows, self.pack, "test", discard=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _add_node(self, nid: str, ntype: str, label: str, summary: str, src: str, attrs: dict[str, object]) -> None:
        self.rows.upsert("node", {"id": nid, "type": ntype, "label": label, "summary": summary, "origin": "extract", "confidence": "confirmed", "attrs_json": json.dumps(attrs)})
        self.rows.upsert("evidence", {"row_key": f"node:{nid}", "seq": 1, "kind": "code" if src == "repo" else "doc", "source": src, "locator_json": "{}", "anchor_json": "{}"})

    def _ask(self, **kwargs: object) -> tuple[list[str], list[str], bool]:
        where = read_where(self.pack, **kwargs)  # type: ignore[arg-type]
        done = execute_query(
            decisions=decisions_in(self.store, self.pack),
            fs=LocalFS(), codec=WikiCodec(), store=self.store, clock=SystemClock(), pack=self.pack,
            evidence_adapters={}, kb_dir=str(self.folder), dump_dir=str(self.folder),
            check_store_fresh=False, question="widget", where=where,
        )
        self.assertTrue(done.ok, done.errors)
        item = done.bundle["s1"]
        return sorted(n["id"] for n in item["items"]), sorted(c["chunk_id"] for c in item["chunk_hits"]), done.ok

    def test_category_include_exclude_and_disjoint_combinations(self) -> None:
        self.assertEqual(self._ask(categories="code")[0], ["fn.pay"])
        self.assertEqual(self._ask(categories="db")[0], ["tbl.orders"])
        self.assertEqual(self._ask(categories="doc")[0], ["pol.refund"])
        self.assertEqual(self._ask(categories="decision")[0], ["dec.mode"])
        self.assertEqual(self._ask(categories="code,db")[0], ["fn.pay", "tbl.orders"])
        self.assertEqual(self._ask(exclude_categories="code,db")[0], ["dec.mode", "pol.refund"])
        self.assertEqual(self._ask(categories="code", types="function")[0], ["fn.pay"])
        # Disjoint category + type cleanly yields zero hits (no FilterError).
        self.assertEqual(self._ask(categories="db", types="function")[0], [])
        # Category absent from this pack cleanly yields zero hits (no unknown type error).
        self.assertEqual(self._ask(categories="log")[0], [])
        self.assertEqual(self._ask(categories="log", state="open")[0], [])
        with self.assertRaises(FilterError):
            read_where(self.pack, categories="bogus")

    def test_exclude_source_filters_rows_and_passages(self) -> None:
        nodes, chunks, _ = self._ask(exclude_sources="docs")
        self.assertEqual(nodes, ["dec.mode", "fn.pay", "tbl.orders"])
        self.assertEqual(chunks, ["c_notes"])
        nodes, chunks, _ = self._ask(exclude_sources="repo,notes")
        self.assertEqual(nodes, ["pol.refund"])
        self.assertEqual(chunks, ["c_docs"])

    def test_cli_accepts_only_alias_and_allows_filters_with_quick_global(self) -> None:
        parser = query._options()
        parsed = parser.parse_args(["--kb", str(self.folder), "widget", "--quick", "--only", "code,db", "--exclude-source", "docs"])
        self.assertEqual(parsed.category, "code,db")
        self.assertEqual(parsed.exclude_source, "docs")
        self.assertTrue(_filters.wants_wide(parsed, mock.Mock(pack=self.pack)))
        where = _filters.where_of(parsed, self.pack, "", SystemClock().now())
        self.assertEqual(where.categories, ("code", "db"))
        self.assertEqual(where.exclude_sources, ("docs",))
        self.assertIn("category code or db", where.said())
        self.assertIn("exclude-source docs", where.said())
        self.assertNotIn("type ", where.said())

        bad = parser.parse_args(["--kb", str(self.folder), "widget", "--quick", "--sort", "updated"])
        with self.assertRaises(FilterError):
            _filters.wants_wide(bad, mock.Mock(pack=self.pack))

    def test_quick_and_global_execute_with_category_exclude_and_impossible(self) -> None:
        empty_found = Found(mock.Mock(findings=lambda _kind, _keys=None: {}), "stale")
        empty_made = Made(lambda _k: None)
        view = CheckedView(
            self.store, self.store, empty_found, empty_made, empty_found,
            empty_found, empty_found, empty_found, empty_found, empty_found, empty_found,
        )
        q_code = search_words(view, self.pack, "widget", [], match_expr, include_stale=False, where=read_where(self.pack, categories="code"))
        self.assertEqual(sorted(q_code.rows), ["fn.pay"])
        q_excl = search_words(view, self.pack, "widget", [], match_expr, include_stale=False, where=read_where(self.pack, exclude_sources="docs,notes"))
        self.assertEqual(sorted(q_excl.rows), ["fn.pay", "tbl.orders"])
        self.assertEqual(q_excl.passages, ())
        q_none = search_words(view, self.pack, "widget", [], match_expr, include_stale=False, where=read_where(self.pack, categories="log"))
        self.assertEqual((q_none.places, q_none.rows, q_none.passages), ((), {}, ()))

        sql = "SELECT id FROM node ORDER BY id"
        w_db = search_wide(view, self.pack, "", "widget", [], sql, include_stale=False, limit=20, where=read_where(self.pack, categories="db"))
        self.assertEqual(sorted(w_db.rows), ["tbl.orders"])
        w_excl = search_wide(view, self.pack, "", "widget", [], sql, include_stale=False, limit=20, where=read_where(self.pack, exclude_sources="docs"))
        self.assertEqual(sorted(w_excl.rows), ["dec.mode", "fn.pay", "tbl.orders"])
        w_none = search_wide(view, self.pack, "", "widget", [], sql, include_stale=False, limit=20, where=read_where(self.pack, categories="log"))
        self.assertEqual((w_none.rows, w_none.selected), ({}, 0))

    def test_multi_kb_category_filter_skips_missing_category_without_error(self) -> None:
        work_pack = TomlPackLoader().load(str(ROOT / "packs" / "work-log"))
        where_db_in_work = read_where(work_pack, categories="db")
        self.assertTrue(where_db_in_work.impossible)
        store_work = SqliteStore(str(self.folder / "work.sqlite"))
        wrows = Rows()
        wrows.upsert("node", {"id": "lesson.1", "type": "lesson", "label": "db lesson", "summary": "db note", "origin": "extract", "confidence": "confirmed", "attrs_json": json.dumps({"learned_on": "2026-01-01", "day": "2026-01-01", "line_id": "L1", "project": "p"})})
        store_work.rebuild(wrows, work_pack, "test", discard=True)
        done = execute_query(
            decisions=decisions_in(store_work, work_pack),
            fs=LocalFS(), codec=WikiCodec(), store=store_work, clock=SystemClock(), pack=work_pack,
            evidence_adapters={}, kb_dir=str(self.folder), dump_dir=str(self.folder),
            check_store_fresh=False, question="db", where=where_db_in_work,
        )
        self.assertTrue(done.ok, done.errors)
        self.assertEqual(done.bundle["s1"]["items"], [])

        # Confirm --every-kb / multi-kb check does not reject --category/--only/--exclude-*.
        p = io.StringIO()
        e = io.StringIO()
        with (
            mock.patch.object(answer, "load_kb_context", side_effect=FileNotFoundError("no kb")),
            redirect_stdout(p),
            redirect_stderr(e),
        ):
            code = answer.main(["--kb", str(self.folder / "a"), "--kb", str(self.folder / "b"), "--only", "db", "widget"])
        self.assertNotIn("is for one KB", e.getvalue())
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
