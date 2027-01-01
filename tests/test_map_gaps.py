"""A source keeps its open references even when most requests could be read."""

from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

import tests  # noqa: F401
from gungye_wiki.adapters.analyzer.python_ast import PythonAstAnalyzer
from gungye_wiki.adapters.call_graph.reader import JavaCallReader, _Given
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.route_map.html_forms import HtmlFormReader
from gungye_wiki.adapters.route_map.ts_calls import TsCallReader
from gungye_wiki.application.map_kb_uc import MapPlan, translate
from gungye_wiki.application.map_uc import RouteMap
from gungye_wiki.application.check_uc import _sources_indexed
from gungye_wiki.application.documents_behind_uc import DocumentsBehind
from gungye_wiki.application.index_uc import SourceStatus
from gungye_wiki.domain.code_facts import FileFacts, RefFact
from gungye_wiki.domain.libraries import Library, compare
from gungye_wiki.domain.extraction import code_candidates
from gungye_wiki.domain.model import Source
from gungye_wiki.domain.route_map import Gap, MapConfig, Unread
from gungye_wiki.ports.lsp import ServerUse


class SourceGaps(unittest.TestCase):
    def setUp(self) -> None:
        self.plan = MapPlan({"web": (Source("web", "code", "web"), "a" * 40)}, MapConfig(), frozenset(), {})

    def test_markup_does_not_need_a_language_server(self) -> None:
        readers = (HtmlFormReader(), TsCallReader())
        found = RouteMap(read_by={"web": {r.name: 1 for r in readers}},
                         gaps=[Gap("call", "dynamic_url", "web", "page.html", 1)],
                         servers=[ServerUse("web", "typescript", "ts", "1", "used")])
        drawn = translate(found, self.plan, readers, {})
        self.assertFalse(drawn.failed)
        self.assertEqual(drawn.map.indexes[0].methods["requests"], "server")
        found.servers.clear()
        self.assertIn("web", translate(found, self.plan, readers, {}).failed)

    def test_package_folder(self) -> None:
        pack = TomlPackLoader().load("packs/code-repo")
        for root in ("repo", "repo/shop", "repo/shop/"):
            for package in (True, False):
                with self.subTest(root, package=package):
                    prefix = "shop/" if root == "repo" else ""
                    files = {prefix + "core/prices.py": "def price_of(): pass\ndef local(): price_of()",
                             prefix + "app/receipts.py": "from shop.core.prices import price_of\ndef receipt(): price_of()"}
                    if package:
                        files[prefix + "__init__.py"] = ""
                    facts = PythonAstAnalyzer(_Given(files)).analyze(Source("inventory", "code", root), "", list(files))
                    found = code_candidates("inventory", facts, pack)
                    self.assertCountEqual([e.row["rel"] for e in found.edges if e.row["rel"] != "contains"], ["calls", "calls", "imports"])
                    self.assertEqual(found.unresolved, 0)

    def test_unconfirmed_import_and_call(self) -> None:
        files = {"orders.py": "from missing import cost\ndef invoice(): cost()"}
        facts = PythonAstAnalyzer(_Given(files)).analyze(Source("inventory", "code", "shop"), "", list(files))
        self.assertEqual(code_candidates("inventory", facts, TomlPackLoader().load("packs/code-repo")).unresolved, 2)

    def test_imports_only_merge_confirmed_files(self) -> None:
        files = {"orders.py": "import missing1, missing2\nfrom prices import cost, tax\n",
                 "prices.py": "def cost(): pass\ndef tax(): pass\n"}
        facts = PythonAstAnalyzer(_Given(files)).analyze(Source("inventory", "code", "shop"), "", list(files))
        orders = next(f for f in facts if f.path == "orders.py")
        self.assertEqual([r.target for r in orders.refs], [None, None, ("prices.py", "")])
        found = code_candidates("inventory", facts, TomlPackLoader().load("packs/code-repo"))
        self.assertEqual(found.unresolved, 2)
        self.assertEqual(sum(e.row["rel"] == "imports" for e in found.edges), 1)

    def test_source_totals(self) -> None:
        statuses = [SourceStatus(name, "main", indexed="a", open_gaps={reason: n})
                    for name, reason, n in (("web", "url-dynamic", 2), ("api", "call-unresolved", 3))]
        with patch("gungye_wiki.application.check_uc.source_status", return_value=statuses):
            result = _sources_indexed(Mock(), "", Mock(), TomlPackLoader().load("packs/code-repo"), Mock(), {}, {}, {}, False, {}, (), DocumentsBehind())
        self.assertIn("web: url-dynamic=2", result.detail)
        self.assertIn("api: call-unresolved=3", result.detail)

    def test_all_waiting_places(self) -> None:
        reader = JavaCallReader()
        places = [(name + ".java", n) for n, name in enumerate(("A", "B", "C"), 2)]
        facts = [FileFacts(path, refs=(RefFact("calls", "", None, n, n),), calls_read=1) for path, n in places]
        lib = Library("Queue", "java", "queue", ("queue",), ())
        found = RouteMap(read_by={"web": {reader.name: 3}}, facts={"web": {reader.name: facts}},
                         gaps=[Gap("call", "unbound_base", "web", p, n, base="SHOP") for p, n in places],
                         into_unread={"web": {"nested": set(places)}},
                         unread=[Unread("web", "bad" + p, "parse_error") for p, _ in places],
                         libraries={"web": compare([lib], {}, [("java", "queue", p, n) for p, n in places], [])})
        drawn = translate(found, self.plan, (), {}, callers=(reader,))
        self.assertCountEqual([g.reason for g in drawn.map.gaps],
                              ["call-unresolved", "base-unbound", "library-unread", "parse-error", "target-not-indexed"])
        for gap in drawn.map.gaps:
            with self.subTest(gap.reason):
                self.assertEqual(gap.waits, 3)
                expected = [("bad" + path, 1, 1) if gap.reason == "parse-error" else (path, n, n) for path, n in places]
                self.assertEqual(list(getattr(gap, "places", ())), expected)
