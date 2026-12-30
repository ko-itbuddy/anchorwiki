from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kagkit.adapters.store.sqlite_store import SqliteStore
from kagkit.application.code_rows import CodeRows, _Writer
from kagkit.application.extract_uc import _job_rows
from kagkit.domain.code_facts import SymbolFact
from kagkit.domain.code_jobs import python_inheritance, recompute
from kagkit.domain.korean_stem import search_text
from kagkit.domain.model import Locator, Rows, Source
from kagkit.domain.node_id import new_id
from kagkit.domain.pack_schema import NO_PACK, EvidenceKindSpec, FieldSpec, NodeTypeSpec, RelSpec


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
        "same_value": (("module",), ("module",)),
        "references": (("document", "module", "procedure", "trigger"), ("module", "table", "external_system")),
        "documents": (("document",), ("module",)),
    }
    types = {kind for src, dst in ends.values() for kind in (*src, *dst)}
    fields = {"job": ("path", "summary_ko", "symbols", "terms_en"), "topic": ("synonyms",)}
    nodes = {kind: NodeTypeSpec(kind, kind, {name: FieldSpec(name, "text") for name in fields.get(kind, ())})
             for kind in types}
    return replace(NO_PACK, node_types=nodes,
                   evidence_kinds={"code": EvidenceKindSpec("code", "code")},
                   rels={name: RelSpec(name, name, src, dst) for name, (src, dst) in ends.items()})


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
