"""Check code jobs, topic search, citations, and incremental refresh."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.store.sqlite_store import SqliteStore
from gungye_wiki.application.code_rows import CodeRows, _Writer
from gungye_wiki.application.extract_uc import ExtractOutcome, _job_inputs, _job_rows, _join_modules, plain_summary
from gungye_wiki.application.index_uc import INDEX, JOBS, index_inputs
from gungye_wiki.domain.code_facts import SymbolFact
from gungye_wiki.domain.code_jobs import python_inheritance, recompute
from gungye_wiki.domain.korean_stem import search_text
from gungye_wiki.domain.model import Locator, Rows, Source
from gungye_wiki.domain.row_hash import compute_row_sha256
from gungye_wiki.domain.node_id import new_id
from gungye_wiki.domain.pack_schema import NO_PACK, EvidenceKindSpec, FieldSpec, NodeTypeSpec, RelSpec
from gungye_wiki.domain.writer_rules import attrs_of
from scripts._wiring import open_packs
from tests.living_codec import WikiCodec
from tests.old_form import commit, git
from tests.test_id_migration import _KB


def track_pack():
    ends = {
        "does": (("module",), ("job",)),
        "done_by": (("job",), ("function", "class")),
        "about": (("module", "job"), ("topic",)),
        "joined": (("module",), ("module",)),
        "guards": (("function", "class"), ("route",)),
        "overrides": (("function",), ("function",)),
        "publishes": (("function", "module"), ("queue", "topic")),
        "consumes": (("function", "module"), ("queue", "topic")),
        "requests": (("function", "class", "module"), ("external_system",)),
        "references": (("document",), ("module",)),
        "documents": (("document",), ("module",)),
    }
    types = {kind for src, dst in ends.values() for kind in (*src, *dst)}
    fields = {"job": ("path", "summary_ko", "symbols", "terms_en"), "topic": ("synonyms",)}
    nodes = {kind: NodeTypeSpec(kind, kind, {name: FieldSpec(name, "text") for name in fields.get(kind, ())})
             for kind in types}
    return replace(NO_PACK, node_types=nodes,
                   evidence_kinds={"code": EvidenceKindSpec("code", "code")},
                   rels={name: RelSpec(name, name, src, dst) for name, (src, dst) in ends.items()})


def with_track_jobs(pack):
    if "job" in pack.node_types:
        return pack
    extra = track_pack()
    code = pack.evidence_kinds["code"]
    nodes = {kind: extra.node_types[kind] for kind in ("job", "topic")}
    rels = {rel: extra.rels[rel] for rel in ("does", "done_by", "about")}
    kinds = {**pack.evidence_kinds, "code": replace(code, node_types=(*code.node_types, *nodes))}
    return replace(pack, node_types={**pack.node_types, **nodes}, evidence_kinds=kinds,
                   rels={**pack.rels, **rels})


class CodeJobsTopicsTest(unittest.TestCase):
    def test_jobs_add_korean_recall_and_only_changed_file_is_recomputed(self):
        files = {
            "checkout.py": [SymbolFact("function", "save_cart", 1, 2), SymbolFact("function", "send_email", 4, 5)],
            "archive.py": [SymbolFact("function", "save_cart", 2, 3)],
        }
        before = recompute(files, files.keys(), {})
        question = "장바구니 저장하는 일은 어디어디서 해?"
        folder = self.enterContext(TemporaryDirectory())
        store = SqliteStore(str(Path(folder) / "search.db"))
        rows, pack = Rows(), track_pack()
        source = Source("sample", "code", ".")
        writer = _Writer(rows, pack, object(), CodeRows(), frozenset())
        rows.upsert("source", {"name": source.name, "kind": source.kind, "location": ".", "main_branch": None,
                               "settings_json": "{}"})
        words = search_text(question).split()
        store.rebuild(rows, pack, "before")
        self.assertEqual(store.search_nodes(words), [])
        for path, jobs in before.items():
            for job in jobs:
                proof = {"source": source.name, "kind": source.kind, "seq": 1, "anchor_json": "{}",
                         "locator_json": Locator("code", {"path": path, "line": job.symbol.line,
                                                          "line_end": job.symbol.line_end}).to_json()}
                _job_rows(rows, writer, pack, source, job, proof)
        store.rebuild(rows, pack, "after", discard=True)
        recalled = {hit["id"].partition("/")[2].partition("::")[0] for hit in store.search_nodes(words, ["job"])}
        self.assertEqual(recalled, {"checkout.py", "archive.py"})
        self.assertEqual(len(before["checkout.py"]), 2)
        revised = {**files, "checkout.py": [SymbolFact("function", "delete_cart", 4, 5)]}
        after = recompute(revised, {"checkout.py"}, before)
        self.assertIs(after["archive.py"], before["archive.py"])
        self.assertEqual(after["checkout.py"][0].symbol.qualname, "delete_cart")

    def test_pack_rows_keep_code_citation(self):
        rows, result = Rows(), CodeRows()
        source = Source("sample", "code", ".")
        path, name = "checkout.py", "save_cart"
        module, symbol = new_id("module", source.name, path), new_id("function", source.name, path, name)
        for key, kind in ((module, "module"), (symbol, "function")):
            rows.upsert("node", {"id": key, "type": kind, "label": key, "summary": "", "attrs_json": "{}",
                                 "origin": "extract", "confidence": "heuristic"})
        job = recompute({path: [SymbolFact("function", name, 2, 4)]}, {path}, {})[path][0]
        locator = Locator("code", {"path": path, "line": 2, "line_end": 4}).to_json()
        proof = {"row_key": f"node:{symbol}", "source": source.name, "kind": "code",
                 "seq": 1, "anchor_json": "{}", "locator_json": locator}
        rows.upsert("evidence", proof)
        _job_rows(rows, _Writer(rows, track_pack(), object(), result, frozenset()), track_pack(), source, job, proof)
        self.assertEqual({r["rel"] for r in rows.table("edge")}, {"does", "done_by", "about"})
        self.assertEqual(rows.get("evidence", (f"node:{symbol}", 1)), proof)
        self.assertTrue(all(row["locator_json"] == locator for row in rows.table("evidence")))

    def test_protocol_import_resolves_without_matching_unrelated_names(self):
        files = {"api.py": "from typing import Protocol\nclass Store(Protocol): pass",
                 "store.py": "from api import Store as Interface\nclass Shop(Interface): pass",
                 "other.py": "class Store: pass\nclass Shop(Store): pass"}
        parents, protocols = python_inheritance(files)
        self.assertEqual(protocols, {("api.py", "Store")})
        self.assertEqual(parents["store.py", "Shop"], (("api.py", "Store"),))
        self.assertEqual(parents["other.py", "Shop"], (("other.py", "Store"),))

    def test_reviewed_summary_is_preserved(self):
        rows = Rows()
        path, name = "app.py", "save_cart"
        node_id = new_id("function", "shop", path, name)
        key = f"node:{node_id}"
        summary = plain_summary("function", name, path)
        node = {"id": node_id, "type": "function", "label": name, "summary": summary,
                "attrs_json": "{}", "origin": "extract", "confidence": "heuristic"}
        rows.upsert("node", node)
        proof = {"row_key": key, "seq": 1, "kind": "code", "source": "shop", "anchor_json": "{}",
                 "locator_json": Locator("code", {"path": path, "line": 1, "line_end": 2}).to_json()}
        rows.upsert("evidence", proof)
        rows.upsert("review", {"row_key": key, "row_sha256": compute_row_sha256("node", node, [proof]),
                               "verdict": "refuted", "reason": "checked", "round": 1,
                               "reviewer_checklist_version": "1", "reviewed_at": "2026-12-31T00:00:00Z"})
        _job_inputs(rows, CodeRows(made={key}))
        self.assertEqual(rows.get("node", (node_id,)), node)

    def test_only_imported_unchanged_module_is_read(self):
        files = {"checkout.py": "from api import Store\nclass Shop(Store): pass\n",
                 "api.py": "from typing import Protocol\nclass Store(Protocol): pass\n"}
        symbols = {"checkout.py": [SymbolFact("class", "Shop", 2, 2)],
                   "api.py": [SymbolFact("class", "Store", 2, 2)], "archive.py": []}
        vcs = Mock()
        vcs.show.side_effect = lambda src, tip, path: files[path]
        _join_modules(Mock(rows=Rows()), Source("shop", "code", "."), "tip", vcs, symbols, {"checkout.py"})
        self.assertEqual([call.args[2] for call in vcs.show.call_args_list], ["checkout.py", "api.py"])

    def test_parent_only_protocol_edit_joins_unchanged_child(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        repo = root / "shop"
        commit(repo, {"parent.py": "class Store: pass\n",
                      "child.py": "from parent import Store\nclass Impl(Store): pass\n",
                      "unrelated.py": "class Other: pass\n"})
        pack = open_packs(TomlPackLoader(), [Path(__file__).resolve().parents[1] / "packs" / "code-repo"])
        pack = with_track_jobs(pack)
        if "joined" not in pack.rels:
            pack = replace(pack, rels={**pack.rels, "joined": track_pack().rels["joined"]})

        def new_kb(folder: Path):
            kb = _KB(folder)
            kb.pack = pack
            kb.codec = WikiCodec(pack=pack)
            kb.source("shop", repo)
            return kb

        def joined(kb: _KB):
            return [row for row in kb.rows().table("edge") if row["rel"] == "joined"]

        kb = new_kb(root)
        first = kb.extract(jobs=True)
        self.assertTrue(first.ok, first.errors)
        self.assertEqual(joined(kb), [])
        commit(repo, {"parent.py": "from typing import Protocol\nclass Store(Protocol): pass\n"})
        join_reads = []

        def join(writer, source, tip, vcs, symbols, changed):
            with patch.object(vcs, "show", wraps=vcs.show) as show:
                _join_modules(writer, source, tip, vcs, symbols, changed)
            join_reads.extend(call.args[-1] for call in show.call_args_list)

        with patch("gungye_wiki.application.extract_uc._join_modules", side_effect=join):
            updated = kb.extract(jobs=True)
        self.assertTrue(updated.ok, updated.errors)
        self.assertNotIn("unrelated.py", join_reads)
        fresh = new_kb(root / "fresh")
        full = fresh.extract(jobs=True)
        self.assertTrue(full.ok, full.errors)
        child, parent = "mod.shop/child.py", "mod.shop/parent.py"
        self.assertEqual({(row["src"], row["dst"]) for row in joined(fresh)}, {(child, parent), (parent, child)})
        self.assertEqual(joined(kb), joined(fresh))

    def test_deleting_last_file_retires_jobs(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        kb = _KB(root)
        if "job" not in kb.pack.node_types:
            kb.pack = with_track_jobs(kb.pack)
            kb.codec = WikiCodec(pack=kb.pack)
        repo = root / "shop"
        commit(repo, {"checkout.py": "def save_cart():\n    return True\n"})
        kb.source("shop", repo)
        job = new_id("job", "shop", "checkout.py", "save_cart")
        plain = kb.extract()
        self.assertTrue(plain.ok, plain.errors)
        self.assertIsNone(kb.rows().get("node", (job,)))
        with_jobs = kb.extract(jobs=True)
        self.assertTrue(with_jobs.ok, with_jobs.errors)
        self.assertIsNotNone(kb.rows().get("node", (job,)))
        (repo / "checkout.py").unlink()
        commit(repo, {})
        outcome = kb.extract(jobs=True)
        self.assertTrue(outcome.ok, outcome.errors)
        self._assert_jobs_checkpoint(kb, repo)
        self.assertIsNone(kb.rows().get("node", (job,)))
        self.assertFalse(any(job in row["row_key"] for row in kb.rows().table("evidence")))

    def test_moving_file_after_plain_extract_retires_jobs(self):
        self._assert_plain_extract_retires_jobs("basket.py")

    def test_deleting_file_after_plain_extract_retires_jobs(self):
        self._assert_plain_extract_retires_jobs(None)

    def test_retiring_jobs_reports_unparseable_remaining_file(self):
        kb, repo = self._jobs_kb()
        commit(repo, {"checkout.py": "def save_cart():\n    return True\n"})
        kb.source("shop", repo)
        first = kb.extract(jobs=True)
        self.assertTrue(first.ok, first.errors)
        self.assertEqual(self._checkout_counts(kb), (1, 4))

        (repo / "checkout.py").unlink()
        commit(repo, {"basket.py": "def broken(\n"})
        outcome = kb.extract(jobs=True)
        self.assertEqual(self._checkout_counts(kb), (0, 0))
        self.assertFalse(outcome.ok)
        self.assertEqual(outcome.exit_code, 1)
        self.assertEqual(outcome.unparsed, ("shop:basket.py",))
        self.assertEqual(outcome.unread, ())
        self.assertTrue(any("basket.py" in error for error in outcome.errors), outcome.errors)
        self._assert_jobs_checkpoint(kb, repo)

    def test_job_move_is_announced_once_after_plain_extract(self):
        kb, outcome = self._assert_plain_extract_retires_jobs("basket.py")
        notice = "shop/checkout.py: 이름이 바뀜 → basket.py"
        self.assertEqual(outcome.notices.count(notice), 1)
        repeated = kb.extract(jobs=True)
        self.assertEqual(repeated.exit_code, 0, repeated.errors)
        self.assertNotIn(notice, repeated.notices)

    def test_reviewed_job_move_is_announced_once(self):
        kb, repo = self._jobs_kb()
        commit(repo, {"checkout.py": "def save_cart():\n    return True\n",
                      "aaa.py": "def list_items():\n    return []\n"})
        kb.source("shop", repo)
        first = kb.extract(jobs=True)
        self.assertEqual(first.exit_code, 0, first.errors)
        old_job = new_id("job", "shop", "checkout.py", "save_cart")
        node_pk, evidence_pk = (old_job,), (f"node:{old_job}", 1)
        kb.review(f"node:{old_job}")
        before = kb.rows()
        self.assertIsNotNone(before.get("node", node_pk))
        self.assertIsNotNone(before.get("evidence", evidence_pk))

        (repo / "checkout.py").rename(repo / "basket.py")
        commit(repo, {})
        plain = kb.extract()
        self.assertEqual(plain.exit_code, 0, plain.errors)
        moved = kb.extract(jobs=True)
        self.assertEqual(moved.exit_code, 0, moved.errors)
        self.assertEqual(moved.notices.count("shop/checkout.py: 이름이 바뀜 → basket.py"), 1)
        after = kb.rows()
        self.assertEqual(after.get("node", node_pk), before.get("node", node_pk))
        self.assertEqual(after.get("evidence", evidence_pk), before.get("evidence", evidence_pk))

        repeated = kb.extract(jobs=True)
        self.assertEqual(repeated.exit_code, 0, repeated.errors)
        self.assertFalse(any("이름이 바뀜" in notice for notice in repeated.notices), repeated.notices)

        commit(repo, {"aaa.py": "def list_items():\n    return [1]\n"})
        updated = kb.extract(jobs=True)
        self.assertEqual(updated.exit_code, 0, updated.errors)
        self.assertFalse(any("이름이 바뀜" in notice for notice in updated.notices), updated.notices)

    def _jobs_kb(self) -> tuple[_KB, Path]:
        root = Path(self.enterContext(TemporaryDirectory()))
        kb = _KB(root)
        if "job" not in kb.pack.node_types:
            kb.pack = with_track_jobs(kb.pack)
            kb.codec = WikiCodec(pack=kb.pack)
        return kb, root / "shop"

    def _assert_jobs_checkpoint(self, kb: _KB, repo: Path) -> None:
        index = kb.rows().get("node", (new_id(INDEX, "shop", ""),))
        self.assertIsNotNone(index)
        assert index is not None
        self.assertEqual(index_inputs(attrs_of(index)).get(JOBS), git(repo, "rev-parse", "HEAD")[:12])

    def _checkout_counts(self, kb: _KB) -> tuple[int, int]:
        rows = kb.rows()
        job = new_id("job", "shop", "checkout.py", "save_cart")
        nodes = int(rows.get("node", (job,)) is not None)
        evidence = sum(job in row["row_key"] for row in rows.table("evidence"))
        return nodes, evidence

    def _assert_plain_extract_retires_jobs(self, destination: str | None) -> tuple[_KB, ExtractOutcome]:
        kb, repo = self._jobs_kb()
        commit(repo, {"checkout.py": "def save_cart():\n    return True\n",
                      "aaa.py": "def list_items():\n    return []\n"})
        kb.source("shop", repo)

        first = kb.extract(jobs=True)
        self.assertTrue(first.ok, first.errors)
        self.assertEqual(self._checkout_counts(kb), (1, 4))
        if destination is None:
            (repo / "checkout.py").unlink()
        else:
            (repo / "checkout.py").rename(repo / destination)
        commit(repo, {})
        plain = kb.extract()
        self.assertTrue(plain.ok, plain.errors)
        final = kb.extract(jobs=True)
        self.assertTrue(final.ok, final.errors)
        self.assertEqual(self._checkout_counts(kb), (0, 0))
        if destination is not None:
            new_job = new_id("job", "shop", destination, "save_cart")
            self.assertIsNotNone(kb.rows().get("node", (new_job,)))
        return kb, final
