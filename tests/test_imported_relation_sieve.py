"""In-memory examples for the read-only imported relation sieve."""

import copy
import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock

import tests  # noqa: F401

from gungye_wiki.adapters.call_graph.plain_code import without_comments
from gungye_wiki.domain.imported import marked
from gungye_wiki.domain.imported_sieve import Edge, Import, Site, Sieve, names
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.row_hash import row_key_for_row
from scripts._imported_sieve import findings

SITE = Site("orders", "order.py", 2)
EDGE: Edge = ("OrderPage", "calls", "createOrder")
ITEM = Import(EDGE, (SITE,), "createOrder")


def _classify(sieve: Sieve, item: Import = ITEM, text: str = "", *, missing: bool = False) -> str:
    code = without_comments(SITE.path, text, imports=False).splitlines()
    return sieve.classify(item, lambda site: code[site.line - 1] if site.line <= len(code) else "", lambda: missing)


class TestSieve(unittest.TestCase):
    def test_another_caller_completes_path(self) -> None:
        tools: list[tuple[Edge, tuple[Site, ...]]] = [
            (("OrderPage", "uses_component", "OrderForm"), ()),
            (("OrderForm", "calls", "createOrder"), ()),
        ]
        self.assertEqual(_classify(Sieve(tools)), "different_caller")
        self.assertEqual(_classify(Sieve(tools + [(EDGE, (SITE,))])), "same_as_tool")

    def test_comment_and_import_do_not_count_as_mentions(self) -> None:
        for text in ("def page():\n    pass  # createOrder\n", "from orders import (\n    createOrder,\n)\n"):
            with self.subTest(text=text):
                self.assertEqual(_classify(Sieve([]), text=text), "not_visible")
        self.assertEqual(_classify(Sieve([]), text="def page():\n    createOrder()\n"), "named_on_line")

    def test_mismatch_at_cited_line_or_missing_target(self) -> None:
        different: Edge = ("OrderPage", "calls", "cancelOrder")
        self.assertEqual(_classify(Sieve([(different, (SITE,))])), "mismatch")
        self.assertEqual(_classify(Sieve([]), missing=True), "mismatch")

    def test_two_explicit_groups_take_priority_over_mismatch(self) -> None:
        self.assertEqual(_classify(Sieve([]), Import(EDGE, (SITE,), "createOrder", "shop", "report"), missing=True), "different_db")
        self.assertEqual(_classify(Sieve([]), Import(EDGE, (SITE,), "createOrder", "shop")), "not_visible")

    def test_read_only_workflow_keeps_all_rows(self) -> None:
        src, rel, dst = EDGE
        edge = {"src": src, "rel": rel, "dst": dst, "origin": "agent", "confidence": "heuristic"}
        key = row_key_for_row("edge", edge)
        proof = {
            "row_key": key, "seq": 1, "kind": "code", "source": SITE.source,
            "locator_json": json.dumps({"path": SITE.path, "line": SITE.line}),
            "anchor_json": json.dumps(marked({}, "sample-tool")),
        }
        nodes = [
            {"id": node, "type": "function", "label": node, "summary": "", "attrs_json": "{}",
             "origin": "agent", "confidence": "heuristic"} for node in (src, dst)
        ]
        rows = Rows({"edge": [edge], "node": nodes, "evidence": [proof]})
        before = copy.deepcopy(rows.to_dict())
        ctx = MagicMock(peers=None, pack=MagicMock(spec=Pack, evidence_kinds={}), kb_dir=Path("."), dump_dir=Path("dumps"))
        view = ctx.codec.look.return_value.__enter__.return_value
        view.everything.return_value = rows
        self.assertEqual(findings(ctx, offline=True), [
            {"row_key": key, "imported_from": "sample-tool", "class": "not_visible",
             "places": [{"source": SITE.source, "place": "order.py:2"}]},
        ])
        view.put.assert_not_called()
        view.delete.assert_not_called()
        self.assertEqual(rows.to_dict(), before)


class TestPlainCode(unittest.TestCase):
    def test_fallback_keeps_newlines_and_word_boundaries(self) -> None:
        text = " # include <header>\nuseful() # comment\na#tag -- comment\n/* a\nb */call() // comment\n<!-- a\nb"
        expected = "\nuseful() \na#tag \n\ncall() \n\n"
        self.assertEqual(without_comments("code.unknown", text, imports=False), expected)
        self.assertEqual(without_comments("code.unknown", "call()/* first\nsecond", imports=False), "call()\n")
        for keyword in ("from", "import", "use", "using", "package", "require", "require_once", "include", "include_once"):
            with self.subTest(keyword=keyword):
                source = f"  {keyword}(library)\n{keyword}_helper()"
                self.assertEqual(without_comments("code.unknown", source, imports=False), f"\n{keyword}_helper()")

    def test_names_require_both_identifier_boundaries(self) -> None:
        self.assertFalse(names("précreateOrder createOrder_ $createOrder createOrder$", "createOrder"))
        self.assertTrue(names("createOrder$ (createOrder)", "createOrder"))
        self.assertFalse(names("createOrder", ""))
