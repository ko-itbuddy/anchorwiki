"""Check verbatim preservation and refusal before a unit is written."""

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from kagkit.adapters.connectors.tool_import import import_tool
from kagkit.domain.redaction import Refusal, RefusedContent
from kagkit.domain.tool_output import read_tool_output
from scripts.connect import main

FIGMA = "https://www.figma.com/design/Abc123/Shop?node-id=1-2"


class TestToolImport(unittest.TestCase):
    def test_verbatim_and_revisions(self) -> None:
        original = b'{\r\n  "version":"4", "document":{"id":"1:2","name":"Cart","type":"FRAME"}\r\n}'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            saved = root / "response.json"
            saved.write_bytes(original)
            first = import_tool("figma", saved, origin_url=FIGMA, source_name="figma", source_dir=tmp)
            unit = root / f"{first['unit_id']}.unit.md"
            stored = unit.read_bytes()
            self.assertIn(original, stored)
            self.assertIn(b"origin_url: " + FIGMA.encode(), stored)
            self.assertIn(b"retrieved_at: ", stored)
            self.assertIn(f"raw_bytes: {len(original)}".encode(), stored)
            saved.write_bytes(original.replace(b'"FRAME"', b'"COMPONENT"'))
            again = import_tool("figma", saved, origin_url=FIGMA, source_name="figma", source_dir=tmp)
            self.assertEqual(again["writes"], 0)
            self.assertEqual(unit.read_bytes(), stored)
            saved.write_bytes(original.replace(b'"4"', b'"5"'))
            updated = import_tool("figma", saved, origin_url=FIGMA, source_name="figma", source_dir=tmp)
            self.assertEqual(updated["status"], "written")
            self.assertIn(saved.read_bytes(), unit.read_bytes())

    def test_refusals(self) -> None:
        rejected = [
            ("figma", '{"isError":true,"document":{"id":"1:2","type":"FRAME"}}'),
            ("figma", '{"document":'),
            ("figma", '{"truncated":true,"document":{"id":"1:2","type":"FRAME"}}'),
            ("figma", '{"document":{"id":"1:2","type":"FRAME","name":"... [truncated]"}}'),
            ("figma", '{"name":"Cart"}'),
            ("jira", '{"fields":{"summary":"A task","description":"This output was truncated"}}'),
            ("jira", '{"fields":{"summary":"A task","description":"A sentence [cut off]"}}'),
            ("jira", '{"fields":{"summary":"A task"}}'),
            ("confluence", '{"title":"A page"}'),
            ("amplitude", '{"name":"A metric","counts":[12]}'),
            ("braze", '{"name":"A campaign","users":[123]}'),
        ]
        for kind, raw in rejected:
            with self.subTest(kind=kind, raw=raw), self.assertRaises(ValueError):
                read_tool_output(kind, raw)

    def test_text_and_mcp_shapes(self) -> None:
        jsx = 'export default function Cart() { return <div>Cart</div>; }'
        self.assertEqual(read_tool_output("figma", jsx)["design_context"], jsx)
        self.assertEqual(read_tool_output("jira", '# Task\nversion: 3\n\nBody')["body"], "Body")
        self.assertEqual(read_tool_output("confluence", '{"body":{"storage":{"value":"A page"}}}')
                         ["body"]["storage"]["value"], "A page")

    def test_cli_default_source_and_refusal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            saved = root / "response.txt"
            saved.write_text("# Article\nversion: 7\n\nA page with a complete paragraph.", encoding="utf-8")
            ctx = SimpleNamespace(fs=None, codec=None, kb_dir=root, dump_dir=root, peers=[])
            url = "https://wiki.example.org/wiki/spaces/SHOP/pages/11"
            argv = ["confluence", "import-tool", str(saved), "--url", url, "--kb", tmp]
            out = io.StringIO()
            with (patch("scripts.connect.load_kb_context", return_value=ctx),
                  patch("scripts.connect.resolve_source_dir", return_value=tmp) as resolve, redirect_stdout(out)):
                self.assertEqual(main(argv), 0)
            self.assertEqual(resolve.call_args.args[-1], "confluence")
            self.assertIn('"status": "written"', out.getvalue())
            refusal = Refusal("unit", "page", "confluence", "body", "private")
            with patch("kagkit.adapters.connectors.tool_import.refuse", side_effect=RefusedContent(refusal)):
                with self.assertRaises(RefusedContent):
                    import_tool("confluence", saved, origin_url=url, source_name="confluence", source_dir=tmp)
