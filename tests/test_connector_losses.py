"""What Figma, Confluence and Jira give is stored, or somebody says that it is not.

The answers are invented, in the shape of the official documents:
https://github.com/figma/rest-api-spec (openapi.yaml: Node, GetFileNodesResponse)
https://confluence.atlassian.com/doc/confluence-storage-format-790796544.html
https://developer.atlassian.com/cloud/confluence/rest/v1/intro/ (_links.next, Data Center)
https://developer.atlassian.com/cloud/confluence/rest/v2/intro/ (_links.next with a cursor, Cloud)
https://developer.atlassian.com/cloud/jira/platform/apis/document/structure/
https://developer.atlassian.com/cloud/jira/platform/rate-limiting/ and
https://developers.figma.com/docs/rest-api/rate-limits/ (429, Retry-After)
"""

from __future__ import annotations

import contextlib
import io
import re
import struct
import sys
import tempfile
import threading
import unittest
import urllib.parse
import zlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import tests  # noqa: E402, F401 - settings of its own

from gungye_wiki.adapters.connectors import _http  # noqa: E402
from gungye_wiki.adapters.connectors.confluence import ConfluenceConnector  # noqa: E402
from gungye_wiki.adapters.connectors.figma import FigmaConnector  # noqa: E402
from gungye_wiki.adapters.connectors.jira import JiraConnector  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.application.connect_uc import check_remote_unit_status  # noqa: E402
from gungye_wiki.domain.confluence_md import confluence_storage_to_markdown, parse_confluence_url  # noqa: E402
from gungye_wiki.domain.given_and_stored import adf_texts, compare, figma_texts, storage_texts  # noqa: E402
from gungye_wiki.domain.jira_md import jira_adf_to_markdown  # noqa: E402
from scripts import connect  # noqa: E402

FILE = "AbCdEf123456"
SITE = "https://bakery.example.net"
WIKI = f"{SITE}/wiki"


def png() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    head = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(b"\0\0")) + chunk(b"IEND", b"")


class Case(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.asked: list[str] = []

    def sync(self, conn, address: str) -> str:
        """The stored text of the unit."""
        conn.keep_images_in(self.folder / "images")
        conn.sync_unit(conn.parse_target(address), source_name="docs", source_dir=str(self.folder / "units"))
        (unit,) = (self.folder / "units").glob("*.unit.md")
        return unit.read_text(encoding="utf-8")

    def assert_all_there(self, texts, stored: str, least: int) -> None:
        res = compare(texts, stored)
        self.assertGreaterEqual(res.given, least)
        self.assertEqual(res.missing, ())


def layer(kind: str, nid: str = "1:1", **more) -> dict:
    return {"id": nid, "name": f"{kind} {nid}", "type": kind, **more}


def words(text: str, **more) -> dict:
    return layer("TEXT", characters=text, **more)


class TestFigma(Case):
    ADDRESS = f"https://www.figma.com/design/{FILE}/App?node-id=12-34"

    def connector(self, screen: dict | None = None, *, image: bool = True, file: dict | None = None,
                  nodes: dict | None = None, **entry) -> FigmaConnector:
        found = nodes or {"12:34": {"document": screen, "components": {}, "componentSets": {}, **entry}}

        def get(url: str, headers: dict) -> dict:
            self.asked.append(url)
            parts = urllib.parse.urlsplit(url)
            ids = urllib.parse.parse_qs(parts.query).get("ids", [""])[0].split(",")
            if "/images/" in url:
                return {"images": {ids[0]: "https://pictures.example.net/a.png" if image else None}}
            if parts.path.endswith("/nodes"):
                return {"version": "7", "nodes": {nid: found.get(nid) for nid in ids}}
            return {"version": "7", "document": file}

        return FigmaConnector(token="fake", http_get_json=get, http_get_bytes=lambda url, headers: png())

    def test_every_text_of_a_big_screen_is_stored(self) -> None:
        groups = [layer("GROUP", f"2:{n}", children=[words(f"문구 {n:03}번")]) for n in range(200)]
        screen = layer("FRAME", "12:34", children=groups)
        conn = self.connector(screen)
        stored = self.sync(conn, self.ADDRESS)
        self.assertEqual(len(re.findall(r"^- 문구 \d{3}번$", stored, re.M)), 200)
        self.assert_all_there(figma_texts(screen), stored, 200)
        self.assertEqual(conn.left_out, ())

    def test_hidden_text_is_left_out_and_counted(self) -> None:
        screen = layer("FRAME", "12:34", children=[
            words("기한 14일"), words("기한 3일", visible=False),
            layer("FRAME", visible=False, children=[words("틀 안의 옛 글"), layer("GROUP", children=[words("더 안쪽")])]),
        ])
        conn = self.connector(screen)
        stored = self.sync(conn, self.ADDRESS)
        self.assertIn("- 기한 14일", stored)
        for hidden in ("기한 3일", "틀 안의 옛 글", "더 안쪽"):
            self.assertNotIn(hidden, stored)
        self.assertEqual(conn.left_out, ("숨긴 글자 3개",))
        self.assertIn("- 가져오지 않은 것: 숨긴 글자 3개", stored)

    def test_text_in_other_kinds_of_layers(self) -> None:
        screen = layer("FRAME", "12:34", children=[
            layer("STICKY", characters="쪽지"), layer("SHAPE_WITH_TEXT", characters="도형"),
            layer("TEXT_PATH", characters="곡선"), layer("CONNECTOR", characters="예"),
            layer("TABLE", children=[layer("TABLE_CELL", characters="칸")]),
            layer("INSTANCE", children=[words("버튼")], annotations=[{"label": "누르면 닫힘"}]), layer("EMBED"),
        ])
        conn = self.connector(screen)
        stored = self.sync(conn, self.ADDRESS)
        self.assert_all_there(figma_texts(screen), stored, 6)
        self.assertIn("(주석) 누르면 닫힘", stored)
        self.assertIn("글자를 알 수 없는 끼워 넣은 층 1개", conn.left_out)

    def test_struck_text_is_marked(self) -> None:
        struck = {"textDecoration": "STRIKETHROUGH"}
        some = {"style": {}, "styleOverrideTable": {"4": struck}}
        screen = layer("FRAME", "12:34", children=[
            words("기한 3일", style=struck),
            words("값 9천원 8천원", characterStyleOverrides=[0, 0, 4, 4, 4], **some),
            words("🙂 옛 새", characterStyleOverrides=[0, 0, 0, 4, 0, 0], **some),
        ])
        stored = self.sync(self.connector(screen), self.ADDRESS)
        self.assertIn("- ~~기한 3일~~", stored)
        self.assertIn("- 값 ~~9천원~~ 8천원", stored)
        self.assertIn("- 🙂 ~~옛~~ 새", stored)

    def test_the_description_of_a_component_and_a_picture_that_did_not_come(self) -> None:
        about = {"12:34": {"key": "k", "name": "버튼", "description": "결제에만 쓴다"}}
        conn = self.connector(layer("COMPONENT", "12:34"), image=False, components=about)
        self.assertIn("- 결제에만 쓴다", self.sync(conn, self.ADDRESS))
        self.assertEqual(conn.left_out, ("화면 그림",))

    def test_screens_inside_sections_are_listed_and_can_be_taken(self) -> None:
        home = layer("FRAME", "3:1", children=[words("안녕")])
        inner = [home, layer("SECTION", "2:2", name="실패"), layer("SECTION", "2:3")]
        file = {"children": [layer("CANVAS", "0:1", children=[
            layer("FRAME", "1:1"), layer("SECTION", "2:1", name="결제"), words("메모"), layer("FRAME", "1:9", visible=False),
        ])]}
        nodes = {
            "2:1": {"document": layer("SECTION", "2:1", children=inner)},
            "2:2": {"document": layer("SECTION", "2:2", children=[layer("FRAME", "3:2")])},
            "3:1": {"document": home},
        }
        conn = self.connector(file=file, nodes=nodes)
        units = conn.list_units(conn.parse_target(FILE))
        self.assertEqual(
            {u["node_id"]: u.get("section") for u in units},
            {"1:1": None, "2:1": None, "3:1": "결제", "2:2": "결제", "2:3": "결제", "3:2": "결제 / 실패"},
        )
        self.assertEqual(conn.left_out, ("숨긴 화면이나 층 1개", "화면, 컴포넌트, 섹션이 아닌 층 1개", "열지 못한 섹션 1개"))
        self.assertEqual(len(self.asked), 3)
        (inside,) = [u for u in units if u["node_id"] == "3:1"]
        self.assertIn("- 안녕", self.sync(conn, inside["origin_url"]))


def macro(name: str, inner: str) -> str:
    return f'<ac:structured-macro ac:name="{name}" ac:schema-version="1">{inner}</ac:structured-macro>'


def param(name: str, value: str) -> str:
    return f'<ac:parameter ac:name="{name}">{value}</ac:parameter>'


def source(text: str) -> str:
    return f"<ac:plain-text-body><![CDATA[{text}]]></ac:plain-text-body>"


def rich(text: str) -> str:
    return f"<ac:rich-text-body><p>{text}</p></ac:rich-text-body>"


def todo(state: str, text: str) -> str:
    return f"<ac:task><ac:task-id>17</ac:task-id><ac:task-status>{state}</ac:task-status><ac:task-body>{text}</ac:task-body></ac:task>"


PAGE = "".join([
    "<h2>환불 <em>규칙</em></h2><p><strong>환불</strong>은 14일 &mdash; <del>옛 기한 3일</del></p>",
    '<p><s>옛 값</s> <span style="color: red; text-decoration: line-through;">지난 문구</span></p>',
    '<p><a href="https://example.org/a?b=1&amp;c=2">바깥 글</a> ',
    '<a href="https://example.org/bare">https://example.org/bare</a></p>',
    '<p><ac:link><ri:page ri:content-title="환불 정책" ri:space-key="SHOP" />',
    "<ac:plain-text-link-body><![CDATA[여기]]></ac:plain-text-link-body></ac:link>",
    '<ac:link><ri:page ri:content-title="배송 정책" /></ac:link>',
    '<ac:link><ri:attachment ri:filename="약관.pdf" /><ac:link-body>약관 <b>전문</b></ac:link-body></ac:link>',
    '<ac:link><ri:user ri:account-id="0" /></ac:link></p>',
    "<table><tbody><tr><th>등급</th><th>기한</th></tr>",
    "<tr><td><p>우수</p></td><td><p>30일</p><ul><li>주말 제외</li></ul></td></tr>",
    '<tr><td>확인</td><td><ac:emoticon ac:name="tick" ac:emoji-fallback="✅" /></td></tr></tbody></table>',
    "<ul><li>가<ul><li>나</li></ul></li><li>다</li></ul>",
    f"<ac:task-list>{todo('complete', '문구 확인')}{todo('incomplete', '배포')}</ac:task-list>",
    macro("code", param("title", "refund.kt") + param("language", "kotlin") + source("val a: List<String> = b && c")),
    macro("noformat", source("a -> b <x> c")),
    macro("info", param("title", "주의") + rich("주말은 세지 않는다")),
    macro("expand", param("title", "예외") + rich("행사 상품")),
    "<p>" + macro("status", param("title", "확정") + param("colour", "Green")) + ' <time datetime="2026-12-01" /></p>',
    '<ac:layout><ac:layout-section ac:type="two_equal"><ac:layout-cell><p>왼쪽</p></ac:layout-cell>',
    "<ac:layout-cell><p>오른쪽</p></ac:layout-cell></ac:layout-section></ac:layout>",
    '<ac:adf-extension><ac:adf-node type="panel"><ac:adf-attribute key="panel-type">note</ac:adf-attribute>',
    "<ac:adf-content><p>새 상자</p></ac:adf-content></ac:adf-node>",
    "<ac:adf-fallback><div><p>새 상자</p></div></ac:adf-fallback></ac:adf-extension>",
    macro("children", param("depth", "2")),
    "<p><ac:placeholder>여기에 쓰세요</ac:placeholder></p>",
    '<p><ac:image><ri:attachment ri:filename="flow.png" /></ac:image></p>',
])
PAGE_LINES = (
    "## 환불 규칙", "환불은 14일 — ~~옛 기한 3일~~", "~~옛 값~~ ~~지난 문구~~",
    "[바깥 글](https://example.org/a?b=1&c=2) https://example.org/bare",
    "여기(페이지: 환불 정책, 공간 SHOP)배송 정책약관 전문(첨부: 약관.pdf)@이름 모름",
    "| 우수 | 30일 주말 제외 |", "| 확인 | ✅ |", "- 가\n  - 나\n- 다", "- [x] 문구 확인\n- [ ] 배포",
    "refund.kt\n```kotlin\nval a: List<String> = b && c\n```", "```\na -> b <x> c\n```",
    "주의\n\n주말은 세지 않는다", "예외\n\n행사 상품", "확정 2026-12-01",
)


class TestConfluence(Case):
    PLACE = "/wiki/rest/api/content"

    def connector(self, routes: dict) -> ConfluenceConnector:
        def get(url: str, headers: dict) -> dict:
            self.asked.append(url)
            parts = urllib.parse.urlsplit(url)
            return routes[parts.path, urllib.parse.parse_qs(parts.query).get("start", ["0"])[0]]

        return ConfluenceConnector(base_url=WIKI, token="fake", email="a@example.invalid",
                                   http_get_json=get, http_get_bytes=lambda url, headers: png())

    def test_a_page_of_every_kind(self) -> None:
        told: list[str] = []
        stored, images = confluence_storage_to_markdown(PAGE, told)
        self.assert_all_there(storage_texts(PAGE), stored, 40)
        self.assertEqual(images, ("flow.png",))
        for line in PAGE_LINES:
            self.assertIn(line, stored)
        self.assertEqual(stored.count("새 상자"), 1)
        self.assertNotIn("Green", stored)
        self.assertEqual(told, ["다른 곳의 내용을 보여 주는 매크로 1개(children)", "언급한 사람 이름 1개", "틀의 안내 글 1개"])

    def test_what_is_decided_from_a_page(self) -> None:
        for text, stored in (
            ("<p>&Zcaron; x&sup2; &#8364; a&nbsp;b</p>", "\u017d x\u00b2 \u20ac a b"),
            ("<p>a&#128;b &#0; &#xD800;</p>", "a\x80b &#0; &#xD800;"),  # a number is that character, as in XML
            ("<p>?a=1&copy=2 &notit; &amp;lt;</p>", "?a=1&copy=2 &notit; &lt;"),  # whole known names, each once
            ("<?xml version='1.0'?><!-- <p>x</p> <![CDATA[y]]> --><title>a <b>b</b></title>", "a b"),
            (macro("code", source("a[b[0] ] > c; <p>&amp;</p>")), "```\na[b[0] ] > c; <p>&amp;</p>\n```"),
        ):
            told: list[str] = []
            self.assertEqual((confluence_storage_to_markdown(text, told)[0], told), (stored, []))
        pictures = '<img src="https://example.org/a/b.png?x=1&amp;y=2" /><ri:attachment ri:filename="가 &amp; 나.JPG" />'
        code = macro("code", source('<ri:attachment ri:filename="no.png" />'))
        self.assertEqual(confluence_storage_to_markdown(pictures + code)[1], ("가 & 나.JPG", "b.png"))

    def test_the_text_of_a_broken_or_hostile_page_is_kept_and_that_is_told(self) -> None:
        for text, kept in (
            ("<p>가 < 나</p>", "가 < 나"), ("<b>가<i>나</b>다", "가나다"), ("<p>가", "가"),
            ('<p class="x>가</p><p class="y">나</p>', '<p class="x>가\n나'), ("<p>글 <who@example.org></p>", "글 <who@example.org>"),
            ("<!-- 가<p>나</p>", "<!-- 가\n나"), ("<![CDATA[ 가<p>나</p>", "<![CDATA[ 가\n나"), ("<![CDA[가]]>", "<![CDA[가]]>"),
            (macro("info", rich("가")).replace("</ac:structured-macro>", "<p>나</p>"), "가\n\n나"),
            ("<div>" * 3000 + "속" + "</div>" * 3000, "속"),
            ('<!DOCTYPE p [<!ENTITY a "가가"><!ENTITY b SYSTEM "file:///etc/hosts">]><p>&a;&b;</p>', "&a;&b;"),
        ):
            told: list[str] = []
            self.assertIn(kept, confluence_storage_to_markdown(text, told)[0])
            self.assertRegex(" ".join(told), "형식이 깨져 글자만 남긴 곳 [0-9]+개")

    def test_the_address_of_a_page(self) -> None:
        site = "https://d.example.com"
        for address, found in (
            ("HTTPS://d.example.com/WIKI/Spaces/S/Pages/5?a#b", ("5", "S")), (f"{site}/spaces/S/overview/?a=1", ("", "S")),
            (f"{site}/x?a=1&PAGEID=7&b", ("7", "")),
            (f"{site}/x#?pageId=7", None), (f"{site}/x?pageId=7x", None), (f"{site}/wiki/spaces/S/pages/5abc", None), ("https://[bad/spaces/S", None),
        ):
            if found:
                page = parse_confluence_url(address)
                self.assertEqual((page["page_id"], page["space_key"], page["host"]), (*found, "d.example.com"))
            else:
                with self.assertRaises(ValueError):
                    parse_confluence_url(address)

    def test_a_list_is_followed_to_its_end(self) -> None:
        def part(first: int, count: int, further: str) -> dict:
            pages = [{"id": str(n), "title": f"글 {n}", "version": {"number": 1}, "_links": {"webui": f"/spaces/SHOP/pages/{n}"}}
                     for n in range(first, first + count)]
            return {"results": pages, "size": count, "_links": {"base": WIKI, **({"next": further} if further else {})}}

        for further in ("/rest/api/content?spaceKey=SHOP&start={}", "/wiki/rest/api/content?spaceKey=SHOP&start={}"):
            conn = self.connector({
                (self.PLACE, "0"): part(0, 50, further.format(50)),
                (self.PLACE, "50"): part(50, 50, further.format(100)),
                (self.PLACE, "100"): part(100, 20, ""),
            })
            units = conn.list_units(conn.parse_target(f"{WIKI}/spaces/SHOP"))
            self.assertEqual(len({u["page_id"] for u in units}), 120)

    def test_a_list_is_not_followed_to_another_service_or_in_a_circle(self) -> None:
        for further in ("https://other.example.org/rest/api/content", "/rest/api/content?start=0"):
            conn = self.connector({(self.PLACE, "0"): {"results": [], "_links": {"next": further}}})
            with self.assertRaisesRegex(ValueError, "not complete"):
                conn.list_units(conn.parse_target(f"{WIKI}/spaces/SHOP"))
        self.assertEqual([url for url in self.asked if not url.startswith(f"{WIKI}/")], [])

    def page(self, **children) -> dict:
        return {
            "id": "7", "title": "환불", "version": {"number": 3, "when": "2026-12-01T00:00:00.000Z"},
            "body": {"storage": {"value": PAGE}}, "metadata": {"labels": {"results": [{"name": "refund"}]}},
            "children": children, "_links": {"webui": "/spaces/SHOP/pages/7", "base": WIKI},
        }

    def test_attachments_of_a_second_part_and_what_is_not_read(self) -> None:
        def attached(name: str) -> dict:
            return {"title": name, "_links": {"download": f"/download/attachments/7/{name}"}}

        first = {"results": [attached("약관.pdf")], "_links": {"next": "/rest/api/content/7/child/attachment?start=25"}}
        conn = self.connector({
            (f"{self.PLACE}/7", "0"): self.page(attachment=first, comment={"results": [{"id": "1"}, {"id": "2"}], "_links": {}}),
            (f"{self.PLACE}/7/child/attachment", "25"): {"results": [attached("flow.png")], "_links": {}},
        })
        stored = self.sync(conn, f"{WIKI}/spaces/SHOP/pages/7")
        self.assertIn("본문에 그림으로 넣지 않은 첨부 1개", conn.left_out)
        self.assertIn("댓글 2개는 읽지 않음", conn.left_out)
        self.assertEqual([what for what in conn.left_out if what.startswith("본문의 그림")], [])
        self.assertIn("댓글 2개는 읽지 않음", stored)

    def test_a_picture_that_is_not_attached_is_told(self) -> None:
        conn = self.connector({(f"{self.PLACE}/7", "0"): self.page()})
        self.sync(conn, f"{WIKI}/spaces/SHOP/pages/7")
        self.assertIn("본문의 그림 1개", conn.left_out)


CLOUD = "https://bakery.atlassian.net/wiki"


class TestConfluenceCloud(Case):
    """Cloud answers in another shape than Data Center; what is stored is the same."""

    ATTACHED = {name: f"/rest/api/content/7/child/attachment/{name}/download" for name in ("flow.png", "약관.pdf")}

    def connector(self, base: str, routes: dict) -> ConfluenceConnector:
        def get(url: str, headers: dict) -> dict:
            self.asked.append(url)
            path = url.removeprefix(base).split("&limit")[0]
            for start, answer in routes.items():
                if path.startswith(start):
                    return answer
            raise _http.ServiceRefused(404, "the service answered 404")

        return ConfluenceConnector(base_url=base, token="fake", http_get_json=get, http_get_bytes=lambda url, headers: png())

    def cloud_page(self, kind: str = "pages") -> dict:
        place = f"/api/v2/{kind}/7"
        attached = [{"id": f"att{n}", "title": name, "downloadLink": link} for n, (name, link) in enumerate(self.ATTACHED.items())]
        return {
            f"{place}/attachments": {"results": attached[:1], "_links": {"base": CLOUD, "next": f"/wiki{place}/more?cursor=x"}},
            f"{place}/more": {"results": attached[1:], "_links": {"base": CLOUD}},
            f"{place}/footer-comments": {"results": [{"id": "1"}], "_links": {}},
            f"{place}/inline-comments": {"results": [{"id": "2"}], "_links": {}},
            place: {
                "id": "7", "status": "current", "title": "환불", "spaceId": "9", "version": {"number": 3, "createdAt": "2026-12-01T00:00:00.000Z"},
                "body": {"storage": {"representation": "storage", "value": PAGE}},
                "labels": {"results": [{"id": "1", "name": "refund", "prefix": "global"}, {"id": "2", "name": "app"}], "_links": {}},
                "_links": {"webui": "/spaces/SHOP/pages/7", "base": CLOUD},
            },
        }

    def test_both_shapes_are_stored_alike(self) -> None:
        old = {"/rest/api/content/7": {
            "id": "7", "title": "환불", "version": {"number": 3, "when": "2026-12-01T00:00:00.000Z"}, "body": {"storage": {"value": PAGE}},
            "metadata": {"labels": {"results": [{"name": "app"}, {"name": "refund"}]}}, "_links": {"webui": "/spaces/SHOP/pages/7", "base": WIKI},
            "children": {"attachment": {"results": [{"title": name, "_links": {"download": link}} for name, link in self.ATTACHED.items()]},
                         "comment": {"results": [{"id": "1"}, {"id": "2"}]}},
        }}
        stored = []
        for base, routes, calls in ((WIKI, old, r"/rest/api/"), (CLOUD, self.cloud_page(), r"/api/v2/")):
            self.asked.clear()
            conn = self.connector(base, routes)
            stored.append(self.sync(conn, f"{base}/spaces/SHOP/pages/7").replace(base, "SITE"))
            self.assertEqual(conn.current_revision({"page_id": "7"}), "3")
            self.assertEqual([url for url in self.asked if not re.match(base + calls, url)], [])
        self.assertEqual(*stored)
        for part in ("version: v3", "app, refund", "2026-12-01", "댓글 2개는 읽지 않음", "본문에 그림으로 넣지 않은 첨부 1개"):
            self.assertIn(part, stored[0])

    def test_a_space_is_listed_to_its_end(self) -> None:
        def part(first: int, count: int, **links) -> dict:
            pages = [{"id": str(n), "title": f"글 {n}", "version": {"number": 2}, "_links": {"webui": f"/spaces/SHOP/pages/{n}"}} for n in range(first, first + count)]
            return {"results": pages, "_links": {"base": CLOUD, **links}}

        conn = self.connector(CLOUD, {
            "/api/v2/spaces?keys=SHOP": {"results": [{"id": "9", "key": "SHOP"}]},
            "/api/v2/spaces/9/pages?limit": part(0, 100, next="/wiki/api/v2/spaces/9/pages?cursor=x"),
            "/api/v2/spaces/9/pages?cursor=x": part(100, 20),
        })
        units = conn.list_units(conn.parse_target(f"{CLOUD}/spaces/SHOP"))
        self.assertEqual(len({u["page_id"] for u in units}), 120)
        self.assertEqual(units[0], {"page_id": "0", "title": "글 0", "origin_url": f"{CLOUD}/spaces/SHOP/pages/0", "unit_kind": "page", "version": "v2"})

    def test_a_space_that_is_not_there(self) -> None:
        conn = self.connector(CLOUD, {"/api/v2/spaces?": {"results": []}})
        with self.assertRaisesRegex(ValueError, "no space with this key"):
            conn.list_units(conn.parse_target(f"{CLOUD}/spaces/SHOP"))

    def test_a_blog_post_and_a_site_address_without_its_folder(self) -> None:
        conn = self.connector(CLOUD, self.cloud_page("blogposts"))
        conn._base_url = CLOUD.removesuffix("/wiki")
        self.assertIn("## 환불 규칙", self.sync(conn, f"{CLOUD}/pages/viewpage.action?pageId=7"))


class TestTokens(Case):
    """A token of Cloud goes to the site and to api.atlassian.com, whichever accepts it, and nowhere else."""

    HOME = "https://bakery.atlassian.net"
    NUMBER = "11111111-2222-3333-4444-555555555555"

    def service(self, *, scoped: bool, answers: dict, refusal: int = 401):
        """Answers like Atlassian Cloud; `sent` keeps every address and whether the token went there."""
        self.sent: list[tuple[str, bool]] = []
        gateway = f"https://api.atlassian.com/ex/{{}}/{self.NUMBER}"

        def get(url: str, headers: dict) -> dict:
            self.sent.append((url, "Authorization" in headers))
            if url == f"{self.HOME}/_edge/tenant_info":
                return {"cloudId": self.NUMBER}
            places = [gateway.format("jira"), gateway.format("confluence")] if scoped else [self.HOME]
            for place in places:
                if url.startswith(f"{place}/"):
                    path = url.removeprefix(place)
                    for start, answer in answers.items():
                        if path.startswith(start):
                            return answer
                    raise _http.ServiceRefused(404, "the service answered 404: nothing is there")
            raise _http.ServiceRefused(refusal if scoped else 401, f"the service answered {refusal if scoped else 401}: no")

        def get_bytes(url: str, headers: dict) -> bytes:
            self.sent.append((url, "Authorization" in headers))
            return png()

        return {"token": "fake", "email": "a@example.invalid", "http_get_json": get, "http_get_bytes": get_bytes}

    def page(self) -> dict:
        place = "/wiki/api/v2/pages/7"
        attached = {"results": [{"title": "flow.png", "downloadLink": "/rest/api/content/7/child/attachment/1/download"}], "_links": {}}
        base = f"https://api.atlassian.com/ex/confluence/{self.NUMBER}/wiki"
        return {
            f"{place}/attachments": attached, f"{place}/footer-comments": {"results": []}, f"{place}/inline-comments": {"results": []},
            place: {"title": "환불", "version": {"number": 3}, "body": {"storage": {"value": PAGE}}, "_links": {"webui": "/spaces/SHOP/pages/7", "base": base}},
        }

    def ticket(self, place: str) -> dict:
        attached = [{"filename": "a.png", "content": f"{place}/rest/api/3/attachment/content/1"}, {"filename": "b.png", "content": "https://other.example.org/b.png"}]
        return {"/rest/api/3/issue/SHOP-7": {"fields": {"summary": "s", "updated": "u", "description": DESCRIPTION, "attachment": attached, "parent": {"key": "SHOP-1"}}}}

    def test_both_kinds_of_tokens_store_the_same(self) -> None:
        gateway = f"https://api.atlassian.com/ex/jira/{self.NUMBER}"
        for place_of_files in (self.HOME, gateway):
            for refusal in (401, 403, 404):
                stored = {}
                for scoped in (False, True):
                    jira = JiraConnector(base_url=self.HOME, **self.service(scoped=scoped, refusal=refusal, answers=self.ticket(place_of_files if scoped else self.HOME)))
                    stored["jira", scoped] = self.sync(jira, f"{self.HOME}/browse/SHOP-7")
                    self.assert_token_stays_home(files=2)
                    wiki = ConfluenceConnector(base_url=f"{self.HOME}/wiki", **self.service(scoped=scoped, refusal=refusal, answers=self.page()))
                    (self.folder / "units" / "jira-shop-7.unit.md").unlink()
                    stored["wiki", scoped] = self.sync(wiki, "7")
                    self.assert_token_stays_home(files=1)
                    for unit in (self.folder / "units").iterdir():
                        unit.unlink()
                for app in ("jira", "wiki"):
                    self.assertEqual(stored[app, True], stored[app, False])
                    self.assertNotIn("api.atlassian.com", stored[app, True])
                    self.assertIn(self.HOME, stored[app, True])

    def assert_token_stays_home(self, files: int) -> None:
        with_token = {urllib.parse.urlsplit(url).netloc for url, token in self.sent if token}
        self.assertLessEqual(with_token, {"bakery.atlassian.net", "api.atlassian.com"})
        self.assertEqual([token for url, token in self.sent if url.endswith("/tenant_info")], [False] * sum("tenant_info" in url for url, _ in self.sent))
        pictures = [(url, token) for url, token in self.sent if "attachment/" in url or url.endswith("b.png")]
        self.assertEqual(len(pictures), files)
        self.assertEqual([token for url, token in pictures if "other.example.org" not in url], [True])
        self.assertEqual([token for url, token in pictures if "other.example.org" in url], [False] * (files - 1))

    def test_the_place_is_found_once(self) -> None:
        jira = JiraConnector(base_url=self.HOME, **self.service(scoped=True, answers=self.ticket(self.HOME)))
        target = jira.parse_target(f"{self.HOME}/browse/SHOP-7")
        for _ in range(3):
            jira.current_revision(target)
        self.assertEqual([urllib.parse.urlsplit(url).netloc for url, _ in self.sent],
                         ["bakery.atlassian.net", "bakery.atlassian.net", "api.atlassian.com", "api.atlassian.com", "api.atlassian.com"])

    def test_a_token_that_the_site_accepts_goes_nowhere_else(self) -> None:
        jira = JiraConnector(base_url=self.HOME, **self.service(scoped=False, answers=self.ticket(self.HOME)))
        jira.current_revision(jira.parse_target("SHOP-7"))
        with self.assertRaisesRegex(_http.ServiceRefused, "404"):
            jira.current_revision(jira.parse_target("SHOP-8"))
        self.assertEqual({urllib.parse.urlsplit(url).netloc for url, _ in self.sent}, {"bakery.atlassian.net"})

    def test_a_refusal_names_the_rights(self) -> None:
        for app, scope in (("jira", "read:jira-work"), ("confluence", "read:page:confluence, read:space:confluence")):
            def get(url: str, headers: dict) -> dict:
                if "tenant_info" in url:
                    return {"cloudId": self.NUMBER}
                raise _http.ServiceRefused(401, "the service answered 401: expired")

            conn = {"jira": JiraConnector, "confluence": ConfluenceConnector}[app](base_url=self.HOME, token="t", http_get_json=get)
            with self.assertRaisesRegex(_http.ServiceRefused, f"expired.*api.atlassian.com.*401.*needs {scope}"):
                conn.current_revision({"ticket_key": "SHOP-7", "page_id": "7"})

    def test_the_first_refusal_is_told_when_the_number_of_the_site_does_not_come(self) -> None:
        for fault in (_http.ServiceRefused(503, "the service answered 503"), ValueError("not JSON"), OSError("no network"), {}, []):
            def get(url: str, headers: dict) -> dict:
                if "tenant_info" not in url:
                    raise _http.ServiceRefused(401, "the service answered 401: expired")
                if isinstance(fault, Exception):
                    raise fault
                return fault

            conn = JiraConnector(base_url=self.HOME, token="t", http_get_json=get)
            with self.subTest(fault=fault), self.assertRaisesRegex(_http.ServiceRefused, "401: expired"):
                conn.current_revision({"ticket_key": "SHOP-7"})

    def test_data_center_never_asks_atlassian(self) -> None:
        def get(url: str, headers: dict) -> dict:
            self.asked.append(url)
            raise _http.ServiceRefused(401, "the service answered 401")

        for site in (SITE, "https://atlassian.net.example.org", "http://bakery.atlassian.net"):
            with self.assertRaises(_http.ServiceRefused):
                JiraConnector(base_url=site, token="t", http_get_json=get).current_revision({"ticket_key": "SHOP-7"})
        self.assertEqual(len(self.asked), 3)


def text(words: str, *marks: dict) -> dict:
    return {"type": "text", "text": words, **({"marks": list(marks)} if marks else {})}


def node(kind: str, *content: dict | str, **attrs) -> dict:
    return {"type": kind, "attrs": attrs, "content": [text(one) if isinstance(one, str) else one for one in content]}


def para(*content: dict | str) -> dict:
    return node("paragraph", *content)


DESCRIPTION = node(
    "doc",
    node("heading", "환불 기한", level=3),
    para("기한은 ", text("3일", {"type": "strike"}), " 14일, ", text("규칙", {"type": "link", "attrs": {"href": "https://example.org/r"}})),
    para(node("status", text="확정", color="green"), " ", node("date", timestamp="1764547200000"), " ", node("emoji", shortName=":x:", text="❌"),
         node("mention", id="0", text="@기획"), node("inlineCard", url="https://example.org/spec")),
    node("taskList", node("taskItem", "문구 확인", state="TODO"), node("taskList", node("taskItem", "번역", state="DONE")),
         node("taskItem", "배포", state="DONE")),
    node("decisionList", node("decisionItem", "14일로 정함", state="DECIDED")),
    node("orderedList", node("listItem", para("셋째"), node("bulletList", node("listItem", para("안쪽")))), order=3),
    node("table", node("tableRow", node("tableHeader", para("우수", {"type": "hardBreak"}, "회원")), node("tableCell", para("30|31일")))),
    node("codeBlock", "SELECT 1 < 2", language="sql"),
    node("panel", para("주말 제외"), panelType="info"),
    node("blockquote", para("옮긴 말")),
    node("expand", node("nestedExpand", para("행사 상품"), title="더"), title="예외"),
    node("layoutSection", node("layoutColumn", para("왼쪽"), width=50)),
    node("mediaSingle", node("media", type="file", id="0", collection="", alt="흐름.png"), node("caption", "그림 설명")),
    node("embedCard", url="https://example.org/board", layout="wide"),
    node("blockCard", url="https://example.org/card"),
    node("rule"),
    node("extension", extensionKey="chart", extensionType="x", text="막대 그림"),
)
DESCRIPTION_LINES = (
    "기한은 ~~3일~~ 14일, [규칙](https://example.org/r)", "확정 2025-12-01 ❌@기획https://example.org/spec",
    "- [ ] 문구 확인", "  - [x] 번역", "- [x] 배포", "- 14일로 정함", "3. 셋째", "  - 안쪽",
    "| 우수 회원 | 30\\|31일 |", "예외", "더",
)


class TestJira(Case):
    ADDRESS = f"{SITE}/browse/SHOP-7"

    def connector(self, **more) -> JiraConnector:
        fields = {"summary": "환불", "description": DESCRIPTION, "updated": "u", **more}

        def get(url: str, headers: dict) -> dict:
            wanted = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["fields"][0].split(",")
            return {"key": "SHOP-7", "fields": {name: value for name, value in fields.items() if name in wanted or wanted == ["*all"]}}

        return JiraConnector(base_url=SITE, token="fake", http_get_json=get, http_get_bytes=lambda url, headers: png())

    def test_a_description_of_every_kind(self) -> None:
        told: list[str] = []
        stored = jira_adf_to_markdown(DESCRIPTION, told)
        self.assert_all_there(adf_texts(DESCRIPTION), stored, 30)
        for line in DESCRIPTION_LINES:
            self.assertIn(line, stored.split("\n"))
        self.assertEqual(told, ["다른 곳의 내용을 보여 주는 칸 1개"])

    def test_an_unknown_kind_keeps_its_text_and_is_told(self) -> None:
        told: list[str] = []
        doc = node("doc", node("newBlock", "바로 글", para("문단"), title="제목"), para("앞 ", node("newInline", text="속")))
        stored = jira_adf_to_markdown(doc, told)
        self.assert_all_there(adf_texts(doc), stored, 5)
        self.assertEqual(told, ["모르는 모양 2개의 꾸밈(newBlock, newInline), 글자는 남김"])

    def test_tickets_that_belong_to_it_and_what_is_not_read(self) -> None:
        blocks = {"name": "Blocks", "inward": "is blocked by", "outward": "blocks"}
        relates = {"name": "Relates", "inward": "relates to", "outward": "relates to"}
        conn = self.connector(
            issuelinks=[{"type": blocks, "outwardIssue": {"key": "SHOP-9"}}, {"type": blocks, "inwardIssue": {"key": "SHOP-3"}},
                        {"type": relates, "inwardIssue": {"key": "SHOP-4"}}],
            parent={"key": "SHOP-1"}, subtasks=[{"key": "SHOP-10"}, {"key": "SHOP-11"}], issuetype={"hierarchyLevel": 1},
            comment={"comments": [{"body": DESCRIPTION}] * 3, "total": 3, "maxResults": 3, "startAt": 0},
            attachment=[{"filename": "a.pdf", "content": f"{SITE}/rest/api/3/attachment/content/1"}],
        )
        stored = self.sync(conn, self.ADDRESS)
        for line in (
            f"blocks(이 티켓이 막고 있음) SHOP-9 ({SITE}/browse/SHOP-9)", f"is blocked by(이 티켓을 막고 있음) SHOP-3 ({SITE}/browse/SHOP-3)",
            "relates to SHOP-4", f"- parent: SHOP-1 ({SITE}/browse/SHOP-1)", f"- subtasks: SHOP-10 ({SITE}/browse/SHOP-10), SHOP-11",
        ):
            self.assertIn(line, stored)
        self.assertEqual(conn.left_out[1:], ("댓글 3개는 읽지 않음", "그림이 아닌 첨부 1개", "이 티켓 아래에 든 티켓 목록"))

    def test_relations_stay_when_the_description_has_all_headings_of_the_template(self) -> None:
        heads = [node("heading", head, level=2) for head in ("배경 및 목적", "요구사항 및 완료 조건", "연관 코드·문서·화면")]
        conn = self.connector(description=node("doc", *heads), parent={"key": "SHOP-1"}, comment={"total": 2, "comments": []})
        stored = self.sync(conn, self.ADDRESS)
        self.assertIn("- parent: SHOP-1", stored)
        self.assertIn("댓글 2개는 읽지 않음", stored)


class TestAddresses(Case):
    """Only the plain reading calls of a site: nothing that is paid for apart, and nothing elsewhere."""

    def answering(self, answer: dict):
        def get(url: str, headers: dict) -> dict:
            self.asked.append(url)
            return answer

        return get

    def test_no_reader_asks_another_address(self) -> None:
        page = {"title": "가", "version": {"number": 1}, "body": {"storage": {"value": "<p>가</p>"}}, "results": [], "_links": {}}
        file = {"version": "1", "document": {}, "nodes": {"12:34": {"document": layer("FRAME")}}}
        for conn, address, allowed in (
            (ConfluenceConnector(base_url=WIKI, token="t", http_get_json=self.answering(page)), f"{WIKI}/spaces/SHOP/pages/7", rf"{WIKI}/(rest/api|api/v2)/"),
            (ConfluenceConnector(base_url=CLOUD, token="t", http_get_json=self.answering(page)), f"{CLOUD}/spaces/SHOP/pages/7", rf"{CLOUD}/api/v2/pages/"),
            (JiraConnector(base_url=SITE, token="t", http_get_json=self.answering({"fields": {"updated": "u"}})), TestJira.ADDRESS, rf"{SITE}/rest/api/3/issue/"),
            (FigmaConnector(token="t", http_get_json=self.answering(file)), TestFigma.ADDRESS, r"https://api\.figma\.com/v1/(files|images)/"),
        ):
            self.asked.clear()
            target = conn.parse_target(address)
            conn.sync_unit(target, source_name="docs", source_dir=str(self.folder / "units"))
            conn.current_revision(target)
            conn.list_units(target)
            self.assertGreaterEqual(len(self.asked), 3)
            self.assertEqual([url for url in self.asked if not re.match(allowed, url)], [])


class TestStatus(Case):
    def test_a_unit_read_in_another_way_is_stale(self) -> None:
        jira = {"fields": {"summary": "s", "updated": "u", "description": DESCRIPTION}}
        wiki = {"title": "가", "version": {"number": 1}, "body": {"storage": {"value": "<p>가</p>"}}}
        file = {"version": "1", "nodes": {"12:34": {"document": layer("FRAME")}}}
        for conn, address in (
            (JiraConnector(base_url=SITE, token="t", http_get_json=lambda url, headers: jira), TestJira.ADDRESS),
            (ConfluenceConnector(base_url=WIKI, token="t", http_get_json=lambda url, headers: wiki), f"{WIKI}/spaces/SHOP/pages/7"),
            (FigmaConnector(token="t", http_get_json=lambda url, headers: file), TestFigma.ADDRESS),
        ):
            target, folder = conn.parse_target(address), self.folder / conn.kind
            conn.sync_unit(target, source_name="docs", source_dir=str(folder), unit_id="one")

            def status() -> dict:
                return check_remote_unit_status(LocalFS(self.folder), conn, target, source_dir=str(folder), unit_id="one").data

            self.assertEqual(status()["status"], "unchanged")
            unit = folder / "one.unit.md"
            text = unit.read_text(encoding="utf-8")
            for other in ("", "reader: 1\n"):
                unit.write_text(text.replace(f"reader: {conn.reader}\n", other), encoding="utf-8")
                self.assertEqual(status()["status"], "stale")
                self.assertIn("sync it again", status()["detail"])


class TestAnswersOfTheService(unittest.TestCase):
    def setUp(self) -> None:
        self.answers: list[tuple[int, dict, bytes]] = []
        case = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                code, headers, body = case.answers.pop(0)
                self.send_response(code)
                for name, value in {**headers, "Content-Length": str(len(body))}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args) -> None:
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.address = f"http://127.0.0.1:{server.server_port}/page-name"

    def ask(self) -> tuple[dict, list[float]]:
        with mock.patch.object(_http.time, "sleep") as sleep, contextlib.redirect_stderr(io.StringIO()):
            answer = _http.safe_get_json(self.address, {})
        return answer, [call.args[0] for call in sleep.call_args_list]

    def test_a_redirect_to_another_place_loses_the_token(self) -> None:
        received: list[tuple[str, str | None]] = []

        class Files(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                received.append((self.path, self.headers.get("Authorization")))
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *args) -> None:
                pass

        other = HTTPServer(("127.0.0.1", 0), Files)
        thread = threading.Thread(target=other.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(other.server_close)
        self.addCleanup(other.shutdown)
        for get in (_http.safe_get_json, _http.safe_get_bytes):
            self.answers = [(302, {"Location": f"http://127.0.0.1:{other.server_port}/file"}, b"")]
            get(self.address, {"Authorization": "Basic fake"})
        self.assertEqual(received, [("/file", None)] * 2)

    def test_it_waits_as_long_as_the_service_says(self) -> None:
        self.answers = [(429, {"Retry-After": "7"}, b""), (429, {}, b""), (200, {}, b'{"a": 1}')]
        self.assertEqual(self.ask(), ({"a": 1}, [7, 5]))

    def test_it_does_not_wait_for_hours(self) -> None:
        self.answers = [(429, {"Retry-After": "86400"}, b"")]
        with self.assertRaisesRegex(_http.ServiceRefused, "try again in 86400 seconds"):
            self.ask()

    def test_every_refusal_says_what_to_do(self) -> None:
        for code, words in ((401, "expired"), (403, "ask for access"), (404, "check the address"), (410, "switched"), (503, "later"), (400, "did not accept")):
            self.answers = [(code, {}, b"")]
            with self.assertRaisesRegex(_http.ServiceRefused, f"{code}.*{words}") as caught:
                self.ask()
            self.assertNotIn("page-name", str(caught.exception))

    def test_a_sign_in_page_is_not_an_answer(self) -> None:
        self.answers = [(200, {"Content-Type": "text/html"}, b"<html>")]
        with self.assertRaisesRegex(ValueError, "sign-in page"):
            self.ask()


class TestCheckCommand(Case):
    def check(self, conn, *addresses: str) -> tuple[int, str]:
        out = io.StringIO()
        with (mock.patch.object(connect, "make_connector", return_value=conn),
              mock.patch.object(sys, "stdin", io.StringIO("\n".join(addresses))),
              contextlib.redirect_stdout(out), contextlib.redirect_stderr(out)):
            code = connect.main([conn.kind, "check"])
        self.assertLess(len(out.getvalue().splitlines()), 20)
        return code, out.getvalue()

    def jira(self) -> JiraConnector:
        fields = {"summary": "숨은 제목", "description": DESCRIPTION, "updated": "u"}
        return JiraConnector(base_url=SITE, token="t", http_get_json=lambda url, headers: {"fields": fields})

    def test_it_counts_and_shows_no_text(self) -> None:
        code, out = self.check(self.jira(), f"{SITE}/browse/SHOP-7", f"{SITE}/browse/SHOP-8")
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"ok jira 1: texts=\d+ stored=\d+ hidden_and_told=0 missing=0 images=0")
        self.assertIn("ok jira: 2 of 2 units complete", out)
        self.assertNotRegex(out, "SHOP|bakery|제목|환불")

    def test_a_loss_is_named_by_its_kind_only(self) -> None:
        with mock.patch("gungye_wiki.adapters.connectors.jira.jira_adf_to_markdown", return_value="기한은"):
            code, out = self.check(self.jira(), TestJira.ADDRESS)
        self.assertEqual(code, 1)
        self.assertRegex(out, r"lost without a word: text \d+")
        self.assertNotIn("SELECT", out)

    def test_a_name_that_somebody_gave_to_a_kind_is_only_counted(self) -> None:
        page = {"title": "가", "version": {"number": 1}, "body": {"storage": {"value": macro("acme-internal-x", "") + macro("children", "")}}}
        wiki = ConfluenceConnector(base_url=WIKI, token="t", http_get_json=lambda url, headers: page)
        code, out = self.check(wiki, f"{WIKI}/spaces/SHOP/pages/7")
        self.assertEqual(code, 0, out)
        self.assertIn("매크로 2개(children 1, 직접 만든 종류 1)", out)
        self.assertNotIn("acme", out)
        self.assertIn("acme-internal-x", wiki.left_out[0])

        ticket = node("doc", node("acmeBlock", para("글"), title="제목"))
        jira = JiraConnector(base_url=SITE, token="t", http_get_json=lambda url, headers: {"fields": {"summary": "s", "updated": "u", "description": ticket}})
        code, out = self.check(jira, TestJira.ADDRESS)
        self.assertEqual(code, 0, out)
        self.assertIn("모르는 모양 1개의 꾸밈(직접 만든 종류 1)", out)
        with mock.patch("gungye_wiki.adapters.connectors.jira.jira_adf_to_markdown", return_value="글"):
            code, lost = self.check(jira, TestJira.ADDRESS)
        self.assertEqual(code, 1)
        self.assertIn("lost without a word: kinds of its own 1", lost)
        self.assertNotIn("acme", out + lost)

    def test_no_error_shows_an_address(self) -> None:
        def fault(url: str, headers: dict) -> dict:
            raise ValueError(f"cannot read {url}")

        conn = JiraConnector(base_url=SITE, token="t", http_get_json=fault)
        code, out = self.check(conn, TestJira.ADDRESS, "https://other.example.org/SHOP-9")
        self.assertEqual(code, 1)
        self.assertNotRegex(out, "SHOP|example")

    def test_the_number_of_units_is_small(self) -> None:
        for addresses in ((), ("a", "b", "c", "d")):
            self.assertEqual(self.check(self.jira(), *addresses)[0], 2)


ASKED = {  # markup of a page -> the texts that have to be found in what was stored
    "parameters": ('<ac:parameter ac:name="title">T</ac:parameter><ac:parameter ac:name="colour"><ri:page ri:content-title="N"/></ac:parameter>x', ["T", "x"]),
    "a parameter that ends itself": ('<ac:parameter ac:name="colour"/>a<ac:parameter ac:name="colour">n</ac:parameter>b', ["a", "b"]),
    "what only gives a form": ('<ac:task-id>7</ac:task-id><ac:adf-fallback>f</ac:adf-fallback>a', ["f", "a"]),
    "a fallback beside its content": ('<ac:adf-content/><ac:adf-fallback>f</ac:adf-fallback>a', ["a"]),
    "an attached image": ('<ac:image> <ri:attachment ri:filename="i.png"/></ac:image><ri:attachment ri:filename="f.pdf"/>', ["f.pdf"]),
    "entities and addresses": ('<a href="?a=1&amp;copy=2">b &lt; c &copy d</a><a href="#top">e</a>', ["?a=1", "copy=2", "b ", " c &copy d", "e"]),
    "comments and sections": ('a<!-- <p>n</p> -->b<![CDATA[<!--c]]>', ["<!--c", "ab"]),
    "a quote that never ends": ('<p x="1>a</p><p>b</p>', ['<p x="1>a', "b"]),
    "an element that never ends": ('<ac:task-id>7<p>a</p>', ["7", "a"]),
}


class TestWhatIsAsked(unittest.TestCase):
    def test_each_kind_of_place(self) -> None:
        for name, (markup, texts) in ASKED.items():
            with self.subTest(name):
                self.assertEqual([text for text, _, hidden in storage_texts(markup) if text.strip() and not hidden], texts)


if __name__ == "__main__":
    unittest.main()
