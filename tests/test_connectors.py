"""Tests for hexagonal Figma & Confluence connectors and packs/confluence-wiki."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.connectors.confluence import ConfluenceConnector  # noqa: E402
from gungye_wiki.adapters.connectors.figma import FigmaConnector  # noqa: E402
from gungye_wiki.adapters.evidence.design_adapter import DesignImageCache  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.domain.confluence_md import confluence_storage_to_markdown, parse_confluence_url  # noqa: E402
from gungye_wiki.domain.design_unit import parse_unit_markdown  # noqa: E402
from gungye_wiki.domain.pack_schema import lint_pack  # noqa: E402


def _make_png(width: int, height: int) -> bytes:
    ihdr = width.to_bytes(4, "big") + height.to_bytes(4, "big") + b"\x08\x02\x00\x00\x00"
    return b"\x89PNG\r\n\x1a\n" + len(ihdr).to_bytes(4, "big") + b"IHDR" + ihdr + b"\x00\x00\x00\x00"


class TestConnectors(unittest.TestCase):
    def test_confluence_wiki_pack_lints_cleanly(self) -> None:
        pack = TomlPackLoader().load(str(ROOT / "packs" / "confluence-wiki"))
        self.assertEqual(lint_pack(pack), [])

    def test_confluence_url_and_xhtml_to_markdown(self) -> None:
        parsed = parse_confluence_url("https://docs.example.com/wiki/spaces/ARCH/pages/42001/System-Design")
        self.assertEqual(parsed["page_id"], "42001")
        self.assertEqual(parsed["space_key"], "ARCH")

        vp = parse_confluence_url("https://wiki.example.com/pages/viewpage.action?pageId=9988")
        self.assertEqual(vp["page_id"], "9988")

        self.assertEqual(parse_confluence_url("777")["page_id"], "777")
        with self.assertRaises(ValueError):
            parse_confluence_url("https://example.com/not-a-wiki")

        xhtml = (
            "<h2>개요</h2>"
            "<p>아키텍처 설명 &amp; <b>포트</b></p>"
            "<ul><li>도메인 순수성</li><li>어댑터 교체</li></ul>"
            '<table><tr><th>역할</th><th>예시</th></tr><tr><td>저장소</td><td>SQLite</td></tr></table>'
            '<ac:image><ri:attachment ri:filename="arch-diagram.png" /></ac:image>'
            '<ac:structured-macro ac:name="code"><ac:parameter ac:name="language">python</ac:parameter>'
            "<ac:plain-text-body><![CDATA[x = 1]]></ac:plain-text-body></ac:structured-macro>"
        )
        md, imgs = confluence_storage_to_markdown(xhtml)
        self.assertIn("## 개요", md)
        self.assertIn("아키텍처 설명 & 포트", md)
        self.assertIn("- 도메인 순수성", md)
        self.assertIn("| 저장소 | SQLite |", md)
        self.assertIn("```python\nx = 1\n```", md)
        self.assertEqual(imgs, ("arch-diagram.png",))

    def test_figma_connector_list_revision_sync_and_canvas_guard(self) -> None:
        def fake_json(url: str, headers: dict[str, str]) -> dict:
            if "depth=1" in url:
                return {"version": "9001"}
            if "depth=2" in url:
                return {
                    "document": {
                        "children": [
                            {
                                "name": "Checkout",
                                "children": [
                                    {
                                        "id": "12:34",
                                        "name": "Refund Modal",
                                        "type": "COMPONENT",
                                        "absoluteBoundingBox": {"width": 480, "height": 320},
                                    },
                                    {
                                        "id": "99:1",
                                        "name": "Full Canvas",
                                        "type": "FRAME",
                                        "absoluteBoundingBox": {"width": 5000, "height": 3000},
                                    },
                                ],
                            }
                        ]
                    }
                }
            if "/nodes?" in url:
                return {
                    "version": "9001",
                    "lastModified": "2025-02-03T04:05:06Z",
                    "nodes": {
                        "12:34": {
                            "document": {
                                "name": "Refund Modal",
                                "type": "COMPONENT",
                                "description": "환불 확인 모달",
                                "children": [{"type": "TEXT", "characters": "확인 버튼"}],
                            }
                        }
                    },
                }
            if "/images/" in url:
                return {"images": {"12:34": "https://img.example.invalid/modal.png"}}
            raise AssertionError(url)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = DesignImageCache(root / "cache")
            conn = FigmaConnector(
                token="fake-for-test",
                http_get_json=fake_json,
                http_get_bytes=lambda u, h: _make_png(480, 320),
                image_cache=cache,
            )
            target = conn.parse_target("https://www.figma.com/design/DemoKey/App?node-id=12-34")
            self.assertEqual(conn.current_revision(target), "9001")
            listed = conn.list_units(target)
            self.assertEqual(len(listed), 2)
            self.assertTrue(listed[0]["within_unit_limit"])
            self.assertFalse(listed[1]["within_unit_limit"])

            src_dir = root / "ui-src"
            spec = conn.sync_unit(target, source_name="ui-src", source_dir=str(src_dir), unit_id="refund-modal")
            self.assertEqual(spec.connector, "figma")
            self.assertEqual(spec.version, "9001")
            self.assertIn("changed_at: 2025-02-03T04:05:06Z\n", (src_dir / "refund-modal.unit.md").read_text(encoding="utf-8"))
            self.assertTrue((src_dir / "refund-modal.unit.md").is_file())
            self.assertTrue(cache.resolve(spec.cached_image_rel).is_file())
            self.assertEqual(list(src_dir.rglob("*.png")), [])

            # Oversized render rejected by DesignImageCache
            big_conn = FigmaConnector(
                token="fake-for-test",
                http_get_json=fake_json,
                http_get_bytes=lambda u, h: _make_png(5000, 3000),
                image_cache=cache,
            )
            with self.assertRaisesRegex(ValueError, "exceed unit limit"):
                big_conn.sync_unit(target, source_name="ui-src", source_dir=str(src_dir), unit_id="too-big")

    def test_confluence_connector_sync_keywords_and_attachments(self) -> None:
        def fake_json(url: str, headers: dict[str, str]) -> dict:
            if "expand=version" in url and "body.storage" not in url:
                return {"version": {"number": 7}}
            return {
                "title": "배포 아키텍처",
                "version": {"number": 7, "when": "2025-03-04T05:06:07.000Z"},
                "body": {
                    "storage": {
                        "value": '<p>무중단 배포 절차</p><ac:image><ri:attachment ri:filename="flow.png" /></ac:image>'
                    }
                },
                "metadata": {"labels": {"results": [{"name": "배포"}, {"name": "아키텍처"}]}},
                "children": {
                    "attachment": {
                        "results": [
                            {"title": "flow.png", "_links": {"download": "/download/flow.png"}}
                        ]
                    }
                },
            }

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = DesignImageCache(root / "cache")
            conn = ConfluenceConnector(
                base_url="https://docs.example.invalid/wiki",
                token="fake-for-test",
                email="user@example.invalid",
                http_get_json=fake_json,
                http_get_bytes=lambda u, h: _make_png(960, 540),
                image_cache=cache,
            )
            target = conn.parse_target("https://docs.example.invalid/wiki/spaces/ENG/pages/555/Deploy")
            self.assertEqual(conn.current_revision(target), "7")
            src_dir = root / "wiki-src"
            spec = conn.sync_unit(target, source_name="wiki-src", source_dir=str(src_dir))
            self.assertEqual(spec.changed_at, "2025-03-04T05:06:07.000Z")
            self.assertEqual(spec.connector, "confluence")
            self.assertEqual(spec.unit_kind, "page")
            self.assertEqual(spec.version, "v7")
            self.assertEqual(spec.keywords, ("배포", "아키텍처"))
            self.assertEqual(spec.image_width, 960)
            self.assertTrue(cache.resolve(spec.cached_image_rel).is_file())
            self.assertEqual(list(src_dir.rglob("*.png")), [])

            re_parsed = parse_unit_markdown((src_dir / f"{spec.unit_id}.unit.md").read_text(encoding="utf-8"))
            self.assertEqual(re_parsed.keywords, ("배포", "아키텍처"))


if __name__ == "__main__":
    unittest.main()
