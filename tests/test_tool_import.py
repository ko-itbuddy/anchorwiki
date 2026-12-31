"""Check verbatim preservation and refusal before a unit is written."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401

from gungye_wiki.adapters.connectors.tool_import import import_tool
from gungye_wiki.domain.redaction import Refusal, RefusedContent
from gungye_wiki.domain.tool_output import read_tool_output
from scripts.connect import main

FIGMA = "https://www.figma.com/design/Abc123/Shop?node-id=1-2"


class TestToolImport(unittest.TestCase):
    def _figma(self, root: Path, file_key: str, name: str, version: str = "4") -> dict:
        saved = root / "response.json"
        saved.write_text(json.dumps({"version": version, "document": {"id": "1:2", "name": name, "type": "FRAME"}}))
        return import_tool("figma", saved, origin_url=FIGMA.replace("Abc123", file_key),
                           source_name="figma", source_dir=str(root))

    def test_figma_rename_keeps_the_revision_even_at_a_legacy_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = self._figma(root, "Abc123", "Cart")
            renamed = self._figma(root, "Abc123", "Trolley")
            self.assertEqual((renamed["status"], renamed["writes"]), ("unchanged", 0))
            unit = root / f"{first['unit_id']}.unit.md"
            unit.rename(root / "Cart-1-2.unit.md")
            legacy = self._figma(root, "Abc123", "Trolley")
            self.assertEqual((legacy["status"], legacy["writes"]), ("unchanged", 0))
            self.assertEqual(len(list(root.glob("*.unit.md"))), 1)
            legacy_path = root / "Cart-1-2.unit.md"
            original = legacy_path.read_bytes()
            with patch("gungye_wiki.adapters.connectors.tool_import.write_unit", side_effect=OSError("write interrupted")):
                with self.assertRaises(OSError):
                    self._figma(root, "Abc123", "Trolley", "5")
            self.assertEqual(legacy_path.read_bytes(), original)
            updated = self._figma(root, "Abc123", "Trolley", "5")
            self.assertEqual((updated["status"], updated["writes"], updated["unit_id"]), ("written", 1, "Cart-1-2"))
            self.assertEqual(list(root.glob("*.unit.md")), [legacy_path])
            self.assertIn("version: 5", legacy_path.read_text())
            self.assertIn("Trolley", legacy_path.read_text())

    def test_figma_same_node_in_different_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = self._figma(root, "Abc123", "Cart")
            second = self._figma(root, "Def456", "Cart")
            self.assertNotEqual(first["unit_id"], second["unit_id"])
            self.assertEqual(len(list(root.glob("*.unit.md"))), 2)

    def _assert_jira_refused_before_writing(self, payload: dict) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            saved = root / "response.json"
            saved.write_text(json.dumps(payload))
            with patch("gungye_wiki.adapters.connectors.tool_import.write_unit") as write:
                with self.assertRaises(ValueError):
                    import_tool("jira", saved, origin_url="https://jira.example.org/browse/DEMO-1",
                                source_name="jira", source_dir=tmp)
                self.assertEqual(write.call_count, 0)
            self.assertEqual(list(root.glob("*.unit.md")), [])

    def test_jira_export_with_pages_remaining(self) -> None:
        self._assert_jira_refused_before_writing({"isLast": False, "fields": {"description": "A complete paragraph."}})

    def test_jira_rejects_truncation_markers_with_long_whitespace(self) -> None:
        for description in ("A paragraph. [" + " " * 32 + "truncated]",
                            "A paragraph. [cut" + " " * 32 + "off]"):
            with self.subTest(description=description):
                self._assert_jira_refused_before_writing({"fields": {"description": description}})

    def test_jira_offset_pagination_requires_the_complete_ticket(self) -> None:
        fields = {"description": "A paragraph."}
        for paging in ({"startAt": 0, "maxResults": 1, "total": 2}, {"offset": 1},
                       {"startAt": False}, {"startAt": None}, {"total": 2, "comments": [{}]},
                       {"startAt": 0, "maxResults": 5, "total": 2, "issues": [{}]}):
            with self.subTest(paging=paging):
                self._assert_jira_refused_before_writing({**paging, "fields": fields})
        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp) / "response.json"
            saved.write_text(json.dumps({"startAt": 0, "maxResults": 1, "total": 1, "fields": fields}))
            result = import_tool("jira", saved, origin_url="https://jira.example.org/browse/DEMO-1",
                                 source_name="jira", source_dir=tmp)
            self.assertEqual((result["status"], result["writes"]), ("written", 1))

    def test_jira_export_with_invalid_adf(self) -> None:
        self._assert_jira_refused_before_writing({"fields": {"description": {"type": "doc", "content": [None]}}})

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
        for newline in ("\n", "\r\n"):
            with self.subTest(newline=newline):
                body = newline.join(("Body", "Continued"))
                text = newline.join(("# Task", "version: 3", "", body))
                self.assertEqual(read_tool_output("jira", text)["body"], body)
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
            with patch("gungye_wiki.adapters.connectors.tool_import.refuse", side_effect=RefusedContent(refusal)):
                with self.assertRaises(RefusedContent):
                    import_tool("confluence", saved, origin_url=url, source_name="confluence", source_dir=tmp)
