"""Fast in-memory tests for impact report renderers and input gates."""

from __future__ import annotations

import struct
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

import tests  # noqa: F401

from scripts import mark_diagram, mark_screen


def _png(width: int, height: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + struct.pack(">II", width, height) + b"\x08\x06\x00\x00\x00"


class TestImpactReport(unittest.TestCase):
    def test_missing_kind_names_id(self) -> None:
        with self.assertRaisesRegex(ValueError, "box-7"):
            mark_diagram.render({"items": [{"id": "box-7", "name": "Box"}]})

    def test_frontend_requires_way_in(self) -> None:
        data = {"items": [{"id": "screen-a", "type": "frontend", "kind": "code"}]}
        with self.assertRaisesRegex(ValueError, "screen-a"):
            mark_diagram.render(data)

    def test_badge_is_html_escaped_and_missing_sublabel_allowed(self) -> None:
        output = mark_diagram.render({"items": [{"id": "a", "kind": "code", "badge": "<img>", "label": "A & B"}]})
        self.assertIn("&lt;img&gt;", output)
        self.assertIn("A &amp; B", output)

    def test_png_size_mismatch_refused(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "now.png").write_bytes(_png(20, 10))
            (base / "after.png").write_bytes(_png(20, 10))
            spec = {"way_in": [{"text": "Open"}], "now": "now.png", "after": "after.png",
                    "size": {"now": [21, 10], "after": [20, 10]}}
            with self.assertRaisesRegex(ValueError, "size.now"):
                mark_screen.render(spec, base)

    def test_unified_json_renders_matching_item_in_both_views(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "now.png").write_bytes(_png(20, 10))
            (base / "after.png").write_bytes(_png(20, 10))
            data = {"title": "Order", "items": [{"id": "ui", "type": "frontend", "kind": "code",
                    "name": "Order summary", "way_in": [{"text": "Home"}], "screen": "s"}], "edges": [],
                    "screens": [{"id": "s", "now": "now.png", "after": "after.png", "size": {"now": [20, 10], "after": [20, 10]},
                    "marks": [{"id": "1", "kind": "code", "label": {"now": "Before", "after": "After"},
                    "now": {"left": 1, "top": 2, "width": 3}, "after": {"left": 1, "top": 2, "width": 3}}],
                    "cards": [{"mark": "1", "kind": "code", "title": "Order summary", "text": "Fee"}]}]}
            diagram = mark_diagram.render(data)
            screen = mark_screen.render(mark_screen._screen(data, "s"), base)
            self.assertIn("Order summary", diagram)
            self.assertIn("Order summary", screen)
            self.assertIn("Before", screen)

    def test_diagram_help_exits_zero(self) -> None:
        with redirect_stdout(StringIO()), self.assertRaises(SystemExit) as caught:
            mark_diagram.main(["--help"])
        self.assertEqual(caught.exception.code, 0)

    def test_screen_help_exits_zero(self) -> None:
        with redirect_stdout(StringIO()), self.assertRaises(SystemExit) as caught:
            mark_screen.main(["--help"])
        self.assertEqual(caught.exception.code, 0)

    def test_cli_masks_secret_tokens_in_html_output(self) -> None:
        import json
        token = "sk-" + "A" * 24
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            src = base / "diagram.json"
            out = base / "diagram.html"
            src.write_text(json.dumps({"title": f"leak {token}", "items": [{"id": "a", "kind": "code", "what": token}]}), encoding="utf-8")
            self.assertEqual(mark_diagram.main([str(src), str(out)]), 0)
            written = out.read_text(encoding="utf-8")
            self.assertNotIn(token, written)


if __name__ == "__main__":
    unittest.main()
