"""Tests for deterministic chunking / ingest."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
import gungye_wiki.adapters  # noqa: E402, F401 - the reader of Markdown
from gungye_wiki.adapters.call_graph.definitions import defined_in
from gungye_wiki.domain.chunking import (  # noqa: E402
    chunk_code_symbols,
    chunk_law_articles,
    chunk_markdown_sections,
    chunk_paper_paragraphs,
    chunk_web_sections,
)


class TestIngest(unittest.TestCase):
    def test_shop_code_chunks_stable(self) -> None:
        src = (ROOT / "examples" / "shop" / "code" / "refunds.py").read_text(encoding="utf-8")
        c1 = chunk_code_symbols("shop-code", "refunds.py", src, defined_in("refunds.py", src) or ())
        c2 = chunk_code_symbols("shop-code", "refunds.py", src, defined_in("refunds.py", src) or ())
        self.assertEqual([c.chunk_id for c in c1], [c.chunk_id for c in c2])
        syms = {c.locator["symbol"] for c in c1}
        self.assertTrue({"check_refund_window", "compute_refundable_amount", "request_refund"}.issubset(syms))

    def test_shop_doc_markdown_chunks(self) -> None:
        src = (ROOT / "examples" / "shop" / "docs" / "refund-policy.md").read_text(encoding="utf-8")
        chunks = chunk_markdown_sections("shop-docs", "refund-policy.md", src)
        self.assertGreaterEqual(len(chunks), 2)
        sections = [c.locator["section"] for c in chunks]
        self.assertTrue(any("환불 가능 기간" in s for s in sections))

    def test_law_paper_web_chunkers(self) -> None:
        law_text = "# 이용규칙\neffective_from: 2025-03-01\nversion: v2\n\n## 제4조 (대출 기간)\n21일로 한다.\n"
        lchunks = chunk_law_articles("lib", "이용규칙.md", law_text)
        self.assertEqual(len(lchunks), 1)
        self.assertEqual(lchunks[0].locator["article"], "제4조")
        self.assertEqual(lchunks[0].locator["effective_from"], "2025-03-01")

        paper_text = "[[page 1]]\nFirst para.\n\nSecond para.\n[[page 2]]\nPage two para.\n"
        pchunks = chunk_paper_paragraphs("p1", "arXiv:2409.13731", paper_text)
        self.assertEqual(len(pchunks), 3)
        self.assertEqual(pchunks[-1].locator["page"], 2)

        web_text = "First paragraph about rules.\n\nSecond paragraph about deadlines."
        wchunks = chunk_web_sections("w1", "https://example.org/rules", web_text)
        self.assertEqual(len(wchunks), 2)
        self.assertTrue(wchunks[0].locator["fragment"].startswith("First paragraph"))


if __name__ == "__main__":
    unittest.main()
