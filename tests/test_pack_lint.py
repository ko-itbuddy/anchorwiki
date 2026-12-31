"""Tests for domain pack loading, linting, scaffolding, and row hashing."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.domain.pack_read import pack_content  # noqa: E402
from gungye_wiki.domain.pack_schema import lint_pack  # noqa: E402
from gungye_wiki.domain.row_hash import (  # noqa: E402
    compute_row_sha256,
    format_row_key,
    parse_row_key,
)


class TestPackLint(unittest.TestCase):
    def setUp(self) -> None:
        self.loader = TomlPackLoader()

    def test_every_pack_is_valid_alone(self) -> None:
        folders = [p.parent for p in sorted((ROOT / "packs").glob("*/pack.toml"))]
        self.assertGreaterEqual(len(folders), 6)
        for folder in folders:
            with self.subTest(folder.name):
                self.assertEqual(lint_pack(self.loader.load(str(folder))), [])

    def test_scaffold_pack_passes_lint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "custom-pack"
            self.loader.scaffold("custom-pack", str(dest))
            pack = self.loader.load(str(dest))
            self.assertEqual(lint_pack(pack), [])

    def test_a_single_text_where_a_list_belongs_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, r'\[rels\.has\]: `src` is no list; .*src = \["item"\]'):
            pack_content({"rels": {"has": {"src": "item"}}}, {}, {}, {})
        with self.assertRaisesRegex(ValueError, "`globs` is no list"):
            pack_content({}, {}, {"extractors": [{"globs": "*.py"}]}, {})

    def test_missing_reviewer_checklist_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "p"
            shutil.copytree(ROOT / "packs" / "code-repo", dest)
            (dest / "reviewer.md").unlink()
            errors = lint_pack(self.loader.load(str(dest)))
            self.assertTrue(any("reviewer.md" in e for e in errors), errors)

    def test_bad_relation_endpoint_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "p"
            shutil.copytree(ROOT / "packs" / "code-repo", dest)
            types_path = dest / "types.toml"
            types_path.write_text(
                types_path.read_text(encoding="utf-8")
                + '\n[rels.bad]\nlabel_ko = "잘못됨"\nsrc = ["nonexistent"]\ndst = ["module"]\n',
                encoding="utf-8",
            )
            errors = lint_pack(self.loader.load(str(dest)))
            self.assertTrue(any("nonexistent" in e for e in errors), errors)

    def test_migration_gap_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "p"
            shutil.copytree(ROOT / "packs" / "code-repo", dest)
            migrations = dest / "migrations"
            last = max(int(p.stem.split("_", 1)[0]) for p in migrations.glob("*.toml"))
            (migrations / f"{last + 2:04d}_gap.toml").write_text(
                'description = "gap"\nsteps = []\n',
                encoding="utf-8",
            )
            errors = lint_pack(self.loader.load(str(dest)))
            self.assertTrue(any("gap" in e for e in errors), errors)

    def test_row_key_round_trip_and_separator_guard(self) -> None:
        rk = format_row_key("edge", ("a", "calls", "b"))
        self.assertEqual(rk, "edge:a|calls|b")
        self.assertEqual(parse_row_key(rk), ("edge", ("a", "calls", "b")))
        with self.assertRaises(ValueError):
            format_row_key("node", ("bad|id",))

    def test_row_hash_ignores_confidence_and_origin(self) -> None:
        row_a = {
            "id": "fn.check",
            "type": "function",
            "label": "check_refund_window",
            "summary": "7 days",
            "attrs_json": '{"symbol":"check_refund_window","path":"refunds.py"}',
            "origin": "extract",
            "confidence": "heuristic",
        }
        row_b = dict(row_a, origin="agent", confidence="confirmed", attrs_json='{"path": "refunds.py", "symbol": "check_refund_window"}')
        ev = [
            {
                "row_key": "node:fn.check",
                "seq": 1,
                "kind": "code",
                "source": "shop-code",
                "locator_json": '{"path":"refunds.py","line":12,"line_end":14}',
                "anchor_json": '{"commit":"abc123"}',
            }
        ]
        h1 = compute_row_sha256("node", row_a, ev)
        h2 = compute_row_sha256("node", row_b, ev)
        self.assertEqual(h1, h2)

        row_c = dict(row_a, summary="14 days")
        self.assertNotEqual(h1, compute_row_sha256("node", row_c, ev))

        ev_changed = [dict(ev[0], locator_json='{"path":"refunds.py","line":15,"line_end":17}')]
        self.assertNotEqual(h1, compute_row_sha256("node", row_a, ev_changed))


if __name__ == "__main__":
    unittest.main()
