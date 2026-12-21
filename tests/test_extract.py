"""Tests for data-driven symbol/edge extraction."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.domain.extraction import extract_code_file  # noqa: E402


class TestExtract(unittest.TestCase):
    def test_extracts_shop_refunds_symbols_and_calls(self) -> None:
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        text = (ROOT / "examples" / "shop" / "code" / "refunds.py").read_text(encoding="utf-8")
        mod, syms, raw_edges = extract_code_file("refunds.py", text, pack.extractors)
        self.assertEqual(mod.node_id, "mod.refunds")
        sym_names = {s.label for s in syms}
        self.assertEqual(
            sym_names,
            {"check_refund_window", "compute_refundable_amount", "request_refund"},
        )
        # request_refund calls check_refund_window, compute_refundable_amount, refund_payment
        calls = {(src, dst) for src, rel, dst in raw_edges if rel == "calls"}
        self.assertIn(("fn.refunds.request_refund", "check_refund_window"), calls)
        self.assertIn(("fn.refunds.request_refund", "refund_payment"), calls)
        # Line numbers match real file.
        check_sym = next(s for s in syms if s.label == "check_refund_window")
        self.assertGreater(check_sym.line, 1)


if __name__ == "__main__":
    unittest.main()
