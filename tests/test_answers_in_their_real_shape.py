"""Every kind of content that Confluence, Jira and Figma document: each word of it is stored, or named as not taken.

A word that a person wrote begins with `qz` in these examples. They are found by themselves in what went in and are
looked for in what came out, so nobody has to list them. The examples are invented; their shapes were read on 2026-12-25:

Confluence  https://confluence.atlassian.com/doc/confluence-storage-format-790796544.html (elements, images, resources)
            https://confluence.atlassian.com/doc/macros-139387.html and the page of each macro (names, parameters)
            https://dac-static.atlassian.com/cloud/confluence/openapi-v2.v3.json (2.0.0: `meta.hasMore`, `_links.next`)
Jira        https://unpkg.com/@atlaskit/adf-schema@57.10.0/dist/json-schema/v1/full.json (nodes and marks of a text)
            https://dac-static.atlassian.com/cloud/jira/platform/swagger-v3.v3.json (issue: `fields`, `names`)
            https://developer.atlassian.com/cloud/jira/platform/rate-limiting/ (`Retry-After`, also with a 5xx)
Figma       https://github.com/figma/rest-api-spec openapi.yaml 0.47.0 (nodes, components, actions, `devStatus`)
            https://developers.figma.com/docs/rest-api/file-node-types/ (annotations)
            https://developers.figma.com/docs/rest-api/file-endpoints/ (403 for a token that is wrong or expired)
"""

from __future__ import annotations

import ast
import contextlib
import io
import json
import re
import sys
import threading
import unittest
import urllib.parse
from collections.abc import Iterable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import tests  # noqa: E402, F401 - settings of its own

from gungye_wiki.adapters.connectors import _http  # noqa: E402
from gungye_wiki.adapters.connectors.confluence import ConfluenceConnector  # noqa: E402
from gungye_wiki.adapters.connectors.figma import FigmaConnector  # noqa: E402
from gungye_wiki.adapters.connectors.jira import JiraConnector  # noqa: E402
from gungye_wiki.domain import confluence_md, given_and_stored, jira_md, kinds  # noqa: E402
from gungye_wiki.domain.confluence_md import confluence_storage_to_markdown  # noqa: E402
from gungye_wiki.domain.jira_md import jira_adf_to_markdown  # noqa: E402
from scripts import connect  # noqa: E402
from tests.test_connector_losses import CLOUD, FILE, SITE, Case, layer, macro, node, para, param, png, rich, source, text, todo  # noqa: E402


def written_by_a_person(example: object) -> set[str]:
    return set(re.findall(r"qz\w+", example if isinstance(example, str) else json.dumps(example, ensure_ascii=False)))


class Words(Case):
    def assert_none_lost(self, example: object, stored: str, told: object, named: str = "") -> None:
        """`named` is the sentence that has to stand for the words that are not stored."""
        lost = {word for word in written_by_a_person(example) if word not in stored}
        if named:
            self.assertIn(named, " ".join(map(str, told)))  # type: ignore[call-overload]
            self.assertTrue(lost, "everything is stored, so the example needs no sentence")
        else:
            self.assertEqual(lost, set())

    def assert_the_check_sees_it(self, example: object, found: Iterable[given_and_stored.Given], stored: str, named: bool) -> None:
        """`connect.py ... check` counts with this comparison on a real account: it may overlook no kind of place."""
        given = list(found)
        self.assertEqual(given_and_stored.compare(iter(given), stored).missing, ())
        if not named:
            self.assertEqual({word for word in written_by_a_person(example) if word not in " ".join(one[0] for one in given)}, set())


ELSEWHERE = "다른 곳의 내용"
CARD = "https://example.org/qzCard"
LINKED = {"type": "link", "attrs": {"href": "https://example.org/qzHref", "title": "qzTitle"}}
ADF: dict[str, tuple] = {  # the kind: an example, and the sentence for what is only named
    "blockCard": (node("blockCard", url=CARD, datasource={"id": "1", "parameters": {"jql": "qzQuery"}, "views": []}), ELSEWHERE),
    "blockTaskItem": (node("taskList", node("blockTaskItem", para("qzTask"), state="DONE")),),
    "blockquote": (node("blockquote", para("qzQuote")),),
    "bodiedExtension": (node("bodiedExtension", para("qzBody"), extensionKey="k", extensionType="t", parameters={"a": "qzSetting"}), ELSEWHERE),
    "bodiedSyncBlock": (node("bodiedSyncBlock", para("qzSynced"), resourceId="r"),),
    "bulletList": (node("bulletList", node("listItem", para("qzItem"))),),
    "caption": (node("mediaSingle", node("media", type="file", id="0"), node("caption", "qzCaption")),),
    "codeBlock": (node("codeBlock", "qzCode", language="qzlang"),),
    "date": (para("qzOn ", node("date", timestamp="1764547200000")),),
    "decisionItem": (node("decisionList", node("decisionItem", "qzDecision", state="DECIDED")),),
    "decisionList": (node("decisionList", node("decisionItem", "qzOne"), node("decisionItem", "qzTwo")),),
    "doc": (node("doc", para("qzDoc")),),
    "embedCard": (node("embedCard", url=CARD, layout="wide"),),
    "emoji": (para(node("emoji", shortName=":qzOwnSign:")),),
    "expand": (node("expand", para("qzInside"), title="qzMore"),),
    "extension": (node("extension", extensionKey="k", extensionType="t", text="qzFallback", parameters={"a": "qzSetting"}), ELSEWHERE),
    "hardBreak": (para("qzAbove", node("hardBreak", text="\n"), "qzBelow"),),
    "heading": (node("heading", "qzHead", level=2),),
    "inlineCard": (para(node("inlineCard", url=CARD), node("inlineCard", data={"url": f"{CARD}2", "name": "qzCardName"})),),
    "inlineExtension": (para(node("inlineExtension", extensionKey="k", extensionType="t", text="qzFallback", parameters={"a": "qzSetting"})), ELSEWHERE),
    "layoutColumn": (node("layoutSection", node("layoutColumn", para("qzLeft")), node("layoutColumn", para("qzRight"))),),
    "layoutSection": (node("layoutSection", node("layoutColumn", para("qzOnly"))),),
    "listItem": (node("bulletList", node("listItem", para("qzA"), node("codeBlock", "qzB"), node("bulletList", node("listItem", para("qzC"))))),),
    "media": (node("mediaSingle", {**node("media", type="external", url="https://example.org/qzPicture.png", alt="qzAlt"), "marks": [LINKED]}),),
    "mediaGroup": (node("mediaGroup", node("media", type="file", id="0", alt="qzOne.pdf"), node("media", type="link", id="1", alt="qzTwo")),),
    "mediaInline": (para({**node("mediaInline", type="file", id="0", alt="qzFile.pdf"), "marks": [LINKED]}),),
    "mediaSingle": (node("mediaSingle", node("media", type="file", id="0", alt="qzAlt")),),
    "mention": (para(node("mention", id="0", text="@qzTeam")),),
    "nestedExpand": (node("expand", node("nestedExpand", para("qzDeep"), title="qzInner"), title="qzOuter"),),
    "orderedList": (node("orderedList", node("listItem", para("qzThird")), order=3),),
    "panel": (node("panel", para("qzPanel"), panelType="custom", panelIcon=":x:", panelIconText="❌"),),
    "paragraph": (para("qzParagraph"),),
    "placeholder": (para(node("placeholder", text="qzPrompt")),),
    "rule": (node("doc", para("qzBefore"), node("rule"), para("qzAfter")),),
    "status": (para(node("status", text="qzState", color="green")),),
    "syncBlock": (node("doc", para("qzNear"), node("syncBlock", resourceId="qzr")), ELSEWHERE),
    "table": (node("table", node("tableRow", node("tableCell", para("qzCell"))), isNumberColumnEnabled=True),),
    "tableCell": (node("table", node("tableRow", node("tableCell", para("qzA"), node("bulletList", node("listItem", para("qzB")))))),),
    "tableHeader": (node("table", node("tableRow", node("tableHeader", para("qzColumn")))),),
    "tableRow": (node("table", node("tableRow", node("tableCell", para("qz1"))), node("tableRow", node("tableCell", para("qz2")))),),
    "taskItem": (node("taskList", node("taskItem", "qzTodo", state="TODO")),),
    "taskList": (node("taskList", node("taskItem", "qzTop"), node("taskList", node("taskItem", "qzBelow"))),),
    "text": (para(text("qzWords")),),
}
MARKS = (  # `link` has words of its own, the others change how a text looks or say where a remark belongs
    "alignment annotation backgroundColor border breakout code dataConsumer em fontSize fragment indentation strike strong subsup textColor underline"
).split()

SIGNED = '<ri:url ri:value="https://example.org/qzPicture.png"/>'
STORAGE: dict[str, tuple] = {  # the element of a page
    "ac:adf-extension": (
        '<ac:adf-extension><ac:adf-node type="panel"><ac:adf-attribute key="panel-type">note</ac:adf-attribute><ac:adf-content><p>qzNew</p>'
        "</ac:adf-content></ac:adf-node><ac:adf-fallback><p>qzNew</p></ac:adf-fallback></ac:adf-extension>",),
    "ac:emoticon": ('<p>qzGlad <ac:emoticon ac:name="qzsmile"/></p>',),
    "ac:image": (
        f'<ac:image ac:alt="qzAlt" ac:title="qzTip" ac:width="20">{SIGNED}<ac:caption><p>qzCaption</p></ac:caption></ac:image>',),
    "ac:inline-comment-marker": ('<p>a <ac:inline-comment-marker ac:ref="0">qzRemarked</ac:inline-comment-marker></p>',),
    "ac:layout": (
        '<ac:layout><ac:layout-section ac:type="two_equal"><ac:layout-cell><p>qzLeft</p></ac:layout-cell><ac:layout-cell><p>qzRight</p>'
        "</ac:layout-cell></ac:layout-section></ac:layout>",),
    "ac:link": (
        '<ac:link ac:anchor="part"><ri:page ri:content-title="qzPage" ri:space-key="QZ"/><ac:link-body>qz<b>Bold</b> qzBody</ac:link-body></ac:link>',),
    "ac:placeholder": ("<p>qzNear <ac:placeholder>qzPrompt</ac:placeholder></p>", "틀의 안내 글 1개"),
    "ac:plain-text-link-body": (
        '<ac:link><ri:attachment ri:filename="qzTerms.pdf"/><ac:plain-text-link-body><![CDATA[qzHere]]></ac:plain-text-link-body></ac:link>',),
    "ac:task": (f"<ac:task-list>{todo('complete', 'qzDone')}{todo('incomplete', '<span>qzOpen</span>')}</ac:task-list>",),
    "ri:attachment": (
        '<ac:link><ri:attachment ri:filename="qzTerms.pdf"><ri:page ri:content-title="qzHome"/></ri:attachment></ac:link>'
        '<ac:image><ri:attachment ri:filename="flow.png"><ri:page ri:content-title="qzOther"/></ri:attachment></ac:image>',),
    "ri:blog-post": ('<ac:link><ri:blog-post ri:content-title="qzNews" ri:posting-day="2026/12/01" ri:space-key="QZ"/></ac:link>',),
    "ri:content-entity": ('<ac:link><ri:content-entity ri:content-id="qz123"/></ac:link>',),
    "ri:shortcut": ('<ac:link><ri:shortcut ri:key="qzjira" ri:parameter="qzABC"/><ac:link-body>qzTicket</ac:link-body></ac:link>',),
    "ri:space": ('<ac:link><ri:space ri:space-key="qzSpace"/></ac:link>',),
    "ri:user": ('<p>qzAsk <ac:link><ri:user ri:userkey="qzkey"/></ac:link></p>', "언급한 사람 이름 1개"),
    "table": ("<table><tbody><tr><th><p>qzHead</p></th><td>qzA<ul><li>qzB</li></ul><table><tbody><tr><td>qzC</td></tr></tbody></table></td></tr></tbody></table>",),
    "text": ("<h1>qzH1</h1><h6>qzH6</h6><p><u>qzU</u><sub>qzSub</sub><sup>qzSup</sup><small>qzS</small></p><blockquote><p>qzQ</p></blockquote>"
             "<pre>qzPre</pre><hr/><ol><li>qzOne<br/>qzTwo</li></ol>",),
}
DOCUMENTED_ELEMENTS = (
    "ac:emoticon ac:image ac:layout ac:layout-cell ac:layout-section ac:link ac:link-body ac:placeholder ac:plain-text-link-body ac:task ac:task-body "
    "ac:task-list ac:task-status ri:attachment ri:blog-post ri:content-entity ri:page ri:shortcut ri:space ri:url ri:user"
).split()  # the page also names `at:...`: they stand in templates, and no template is read

BODY = rich("qzBody")
MACROS: dict[str, tuple] = {  # those with words of their own; every other one shows what stands elsewhere
    "chart": (macro("chart", param("title", "qzTitle") + param("subTitle", "qzBelow") + param("xLabel", "qzAxis") + BODY),),
    "code": (macro("code", param("title", "qzFile") + param("theme", "x") + param("collapse", "true") + source("qzCode <b>qzTag</b>")),),
    "column": (macro("column", param("width", "50%") + BODY),),
    "details": (macro("details", param("id", "qzId") + param("label", "qzLabel") + BODY),),
    "excerpt": (macro("excerpt", param("name", "qzName") + param("hidden", "true") + BODY),),
    "expand": (macro("expand", param("title", "qzMore") + BODY),),
    "html": (macro("html", source("<p>qzRaw</p>")),),
    "info": (macro("info", param("title", "qzTitle") + param("icon", "false") + BODY),),
    "jira": ("<p>" + macro("jira", param("key", "qzKey") + param("server", "x")) + "</p>",),
    "noformat": (macro("noformat", param("nopanel", "true") + source("qzPlain")),),
    "note": (macro("note", param("title", "qzTitle") + BODY),),
    "panel": (macro("panel", param("title", "qzTitle") + param("borderStyle", "solid") + BODY),),
    "section": (macro("section", param("border", "qzyes") + BODY),),
    "status": ("<p>" + macro("status", param("title", "qzState") + param("colour", "Green")) + "</p>",),
    "tip": (macro("tip", param("title", "qzTitle") + BODY),),
    "toc-zone": (macro("toc-zone", param("separator", "pipe") + BODY),),
    "warning": (macro("warning", param("title", "qzTitle") + BODY),),
}
FROM_THE_PAGE_ITSELF = {"anchor", "toc"}  # a place in the page, and its own headings again

ALIAS = {"type": "VARIABLE_ALIAS", "id": "VariableID:1:2"}
WEB = {"type": "URL", "url": "https://example.org/qzLinked"}
NOTED = {"annotations": [{"label": "qzNote"}]}
WITH_CHILD = {"children": [layer("TEXT", "9:9", characters="qzChild")], **NOTED}
FIGMA: dict[str, tuple] = {  # the layer as it stands in a screen
    "BOOLEAN_OPERATION": (layer("BOOLEAN_OPERATION", **WITH_CHILD),),
    "COMPONENT": (layer("COMPONENT", **WITH_CHILD),),
    "COMPONENT_SET": (layer("COMPONENT_SET", **WITH_CHILD),),
    "CONNECTOR": (layer("CONNECTOR", characters="qzYes"),),
    "ELLIPSE": (layer("ELLIPSE", **NOTED),),
    "EMBED": (layer("EMBED"), "글자를 알 수 없는 끼워 넣은 층 1개"),
    "FRAME": (layer("FRAME", devStatus={"type": "READY_FOR_DEV", "description": "qzChanged"}, **WITH_CHILD),),
    "GROUP": (layer("GROUP", **WITH_CHILD),),
    "INSTANCE": (layer("INSTANCE", componentId="5:5", componentProperties={"qzLabel#1:0": {"type": "TEXT", "value": "qzChild"}}, **WITH_CHILD), "부품 속성 1개"),
    "LINE": (layer("LINE", **NOTED),),
    "LINK_UNFURL": (layer("LINK_UNFURL"), "글자를 알 수 없는 끼워 넣은 층 1개"),
    "RECTANGLE": (layer("RECTANGLE", interactions=[{"trigger": {"type": "ON_CLICK"}, "actions": [WEB]}], **NOTED),),
    "REGULAR_POLYGON": (layer("REGULAR_POLYGON", **NOTED),),
    "SECTION": (layer("SECTION", devStatus={"type": "COMPLETED", "description": "qzFinished"}, **WITH_CHILD),),
    "SHAPE_WITH_TEXT": (layer("SHAPE_WITH_TEXT", characters="qzShape"),),
    "SLICE": (layer("SLICE"),),
    "STAR": (layer("STAR", **NOTED),),
    "STICKY": (layer("STICKY", characters="qzSticky"),),
    "TABLE": (layer("TABLE", children=[layer("TABLE_CELL", characters="qzCell")]),),
    "TABLE_CELL": (layer("TABLE", children=[layer("TABLE_CELL", characters="qzOne"), layer("TABLE_CELL", characters="qzTwo")]),),
    "TEXT": (layer("TEXT", characters="qzHere or qzThere", characterStyleOverrides=[0] * 10 + [2] * 7, style={"hyperlink": WEB},
                   styleOverrideTable={"2": {"hyperlink": {"type": "URL", "url": "https://example.org/qzOther"}}}),),
    "TEXT_PATH": (layer("TEXT_PATH", characters="qzCurve"),),
    "TRANSFORM_GROUP": (layer("TRANSFORM_GROUP", **WITH_CHILD),),
    "VECTOR": (layer("VECTOR", **NOTED),),
    "WASHI_TAPE": (layer("WASHI_TAPE"),),
    "WIDGET": (layer("WIDGET", **WITH_CHILD), "글자를 알 수 없는 끼워 넣은 층 1개"),
}
NOT_IN_A_SCREEN = {"CANVAS", "DOCUMENT"}  # a page and the file: a unit is always below them


class TestEveryDocumentedKind(Words):
    def test_the_program_and_these_tables_name_the_same_kinds(self) -> None:
        self.assertEqual(kinds.OF_JIRA, frozenset(ADF))
        self.assertEqual(kinds.OF_FIGMA, frozenset(FIGMA) | NOT_IN_A_SCREEN)
        self.assertLessEqual(frozenset(MACROS) | FROM_THE_PAGE_ITSELF, kinds.OF_CONFLUENCE)
        used = (jira_md._INLINE, jira_md._CARDS, jira_md._MEDIA, jira_md._ELSEWHERE, jira_md._HOLDERS)
        self.assertLessEqual(frozenset().union(*used), kinds.OF_JIRA)

    def test_every_element_that_the_program_or_the_documentation_names_has_an_example(self) -> None:
        shown = "".join(example for table in (STORAGE, MACROS) for example, *_ in table.values())
        inside = {name for module in (confluence_md, given_and_stored) for one in ast.walk(ast.parse(Path(module.__file__).read_text(encoding="utf-8")))
                  if isinstance(one, ast.Constant) and isinstance(one.value, str) for name in one.value.split() if re.fullmatch(r"(ac|ri):[\w-]+", name)}
        older = {"ac:macro", "ac:task-uuid", "ac:emoji-fallback"}  # another name of a macro, a number, and an attribute tried in test_connector_losses
        self.assertEqual({name for name in inside | set(DOCUMENTED_ELEMENTS) if name not in shown} - older, set())

    def test_the_text_of_a_ticket(self) -> None:
        for kind, (example, *named) in ADF.items():
            with self.subTest(kind):
                self.assertIn(f'"type": "{kind}"', json.dumps(example))
                told: list[str] = []
                stored = jira_adf_to_markdown(node("doc", example), told)
                self.assert_none_lost(example, stored, told, *named)
                self.assert_the_check_sees_it(example, given_and_stored.adf_texts(example), stored, bool(named))
                self.assertEqual(bool(told), bool(named), told)

    def test_a_marked_text_stays(self) -> None:
        for kind in MARKS:
            self.assertIn("qzMarked", jira_adf_to_markdown(para(text("qzMarked", {"type": kind, "attrs": {}}))))
        example = para(text("qzHere", LINKED))
        self.assert_none_lost(example, jira_adf_to_markdown(example), [])

    def test_the_text_of_a_page(self) -> None:
        for kind, (example, *named) in {**STORAGE, **MACROS}.items():
            with self.subTest(kind):
                told: list[str] = []
                stored, _ = confluence_storage_to_markdown(example, told)
                self.assert_none_lost(example, stored, told, *named)
                self.assert_the_check_sees_it(example, given_and_stored.storage_texts(example), stored, bool(named) or kind in MACROS)
                self.assertEqual(bool(told), bool(named), told)

    def test_a_macro_that_shows_what_stands_elsewhere_is_named(self) -> None:
        for kind in sorted(kinds.OF_CONFLUENCE - frozenset(MACROS) - FROM_THE_PAGE_ITSELF):
            told: list[str] = []
            confluence_storage_to_markdown(macro(kind, param("labels", "x")), told)
            self.assertEqual(told, [f"다른 곳의 내용을 보여 주는 매크로 1개({kind})"])
        told = []
        self.assertIn("qzQuery", confluence_storage_to_markdown(macro("jira", param("jqlQuery", "qzQuery")), told)[0])
        self.assertEqual(told, ["다른 곳의 내용을 보여 주는 매크로 1개(jira)"])

    def test_a_picture_named_like_its_file_brings_no_name_into_the_text(self) -> None:
        picture = '<ac:image ac:alt="flow.png"><ri:attachment ri:filename="flow.png"/></ac:image>'
        self.assertEqual(confluence_storage_to_markdown(picture), ("", ("flow.png",)))
        self.assertTrue(given_and_stored.compare(given_and_stored.storage_texts(picture), "").ok)

    def test_the_layers_of_a_screen(self) -> None:
        for kind, (example, *named) in FIGMA.items():
            with self.subTest(kind):
                conn = self.figma(layer("FRAME", "12:34", children=[layer("TEXT", "8:8", characters="첫 글"), example]))
                stored = self.sync(conn, f"https://www.figma.com/design/{FILE}/App?node-id=12-34")
                words = {word for word in written_by_a_person(example) if word not in stored}
                self.assertEqual(words - {"qzLabel"}, set())
                self.assert_the_check_sees_it(example, given_and_stored.figma_texts(example), stored, bool(named))
                self.assertEqual([name for name in named if name not in " ".join(conn.left_out)], [])

    def figma(self, screen: dict, **entry) -> FigmaConnector:
        def get(url: str, headers: dict) -> dict:
            if "/images/" in url:
                return {"err": None, "images": {"12:34": "https://pictures.example.net/a.png"}}
            return {"name": "f", "version": "7", "nodes": {"12:34": {"document": screen, "components": {}, "componentSets": {}, **entry}}}

        return FigmaConnector(token="fake", http_get_json=get, http_get_bytes=lambda url, headers: png())

    def test_a_component_with_its_properties_variables_and_addresses(self) -> None:
        about = {"key": "k", "name": "버튼", "description": "qzUse", "documentationLinks": [{"uri": "https://example.org/qzGuide"}], "remote": False}
        screen = layer("COMPONENT", "12:34", boundVariables={"itemSpacing": ALIAS, "fills": [ALIAS]},
                       componentPropertyDefinitions={"qzSize": {"type": "VARIANT", "defaultValue": "qzBig", "variantOptions": ["qzBig", "qzSmall"]}},
                       children=[layer("TEXT", characters="첫 글", boundVariables={"characters": {**ALIAS, "id": "VariableID:3:4"}})])
        conn = self.figma(screen, components={"12:34": about})
        stored = self.sync(conn, f"https://www.figma.com/design/{FILE}/App?node-id=12-34")
        self.assert_none_lost(about, stored, conn.left_out)
        self.assertIn("변수 2개의 이름", conn.left_out)
        self.assertIn("부품 속성 1개", conn.left_out)


TICKET = {  # field of an issue: its value, and whether its words are stored
    "summary": ("qzSummary", True), "description": (node("doc", para("qzDescription")), True), "labels": (["qzlabel"], True),
    "components": ([{"id": "1", "name": "qzpart"}], True), "status": ({"name": "qzstatus", "statusCategory": {"key": "new"}}, True),
    "issuetype": ({"name": "qzType", "hierarchyLevel": 0}, True), "parent": ({"key": "QZP-1", "fields": {"summary": "s"}}, True),
    "subtasks": ([{"key": "QZS-2"}], True), "issuelinks": ([{"type": {"name": "Blocks", "outward": "blocks"}, "outwardIssue": {"key": "QZL-3"}}], True),
    "environment": (node("doc", para("qzEnvironment")), False), "priority": ({"name": "qzHigh"}, False), "duedate": ("2026-12-31", False),
    "assignee": ({"displayName": "qzSomebody"}, False), "fixVersions": ([{"name": "qzNext"}], False),
    "worklog": ({"startAt": 0, "maxResults": 20, "total": 1, "worklogs": [{"comment": node("doc", para("qzWorked"))}]}, False),
    "customfield_10001": (node("doc", para("qzCriteria")), False), "customfield_10002": (3.0, False),
    "customfield_10003": ({"value": "qzOption", "child": {"value": "qzBelow"}}, False),
}
EMPTY = {"customfield_1": None, "customfield_2": [], "customfield_3": "", "customfield_4": node("doc"), "security": None,
         "worklog": {"startAt": 0, "maxResults": 20, "total": 0, "worklogs": []}, "votes": {"votes": 0}, "created": "2026-12-01"}


class TestFieldsOfATicket(Words):
    def read(self, fields: dict) -> tuple[JiraConnector, str]:
        def get(url: str, headers: dict) -> dict:
            asked = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            self.assertEqual((asked["fields"], asked["expand"]), (["*all"], ["names"]))
            return {"key": "SHOP-7", "fields": {"updated": "u", **fields}, "names": {name: f"칸 {name}" for name in fields}}

        conn = JiraConnector(base_url=SITE, token="t", http_get_json=get)
        return conn, self.sync(conn, f"{SITE}/browse/SHOP-7")

    def test_each_field_is_stored_or_named(self) -> None:
        conn, stored = self.read({name: value for name, (value, _) in TICKET.items()})
        for name, (value, kept) in TICKET.items():
            with self.subTest(name):
                self.assertEqual({word for word in written_by_a_person(value) if word not in stored}, set() if kept else written_by_a_person(value))
                self.assertEqual(f"칸 {name}" in stored, not kept)
        for key in ("QZP-1", "QZS-2", "QZL-3"):
            self.assertIn(key, stored)
        (told,) = [what for what in conn.left_out if "읽지 않은 칸" in what]
        self.assertEqual(getattr(told, "without_own_names"), "내용이 있지만 읽지 않은 칸 9개")

    def test_an_empty_field_is_not_named(self) -> None:
        self.assertEqual(self.read({"summary": "환불", **EMPTY})[0].left_out, ())


class TestLabelsOfCloud(Words):
    def test_more_labels_than_an_answer_includes(self) -> None:
        """`include-labels` gives 50 and says `hasMore`, without a `next`."""
        labels = [{"id": str(n), "name": f"qzlabel{n:02}"} for n in range(60)]
        page = {"id": "7", "title": "환불", "version": {"number": 1}, "body": {"storage": {"value": "<p>글</p>"}}, "_links": {},
                "labels": {"results": labels[:50], "meta": {"hasMore": True, "cursor": "c"}, "_links": {"self": "/wiki/api/v2/pages/7/labels"}}}

        def get(url: str, headers: dict) -> dict:
            self.asked.append(url)
            path = urllib.parse.urlsplit(url).path
            return page if path.endswith("/7") else {"results": labels if path.endswith("/labels") else [], "_links": {}}

        stored = self.sync(ConfluenceConnector(base_url=CLOUD, token="t", http_get_json=get), f"{CLOUD}/spaces/SHOP/pages/7")
        self.assert_none_lost(labels, stored, [])
        page["labels"]["meta"]["hasMore"] = False  # type: ignore[index]
        self.asked.clear()
        self.sync(ConfluenceConnector(base_url=CLOUD, token="t", http_get_json=get), f"{CLOUD}/spaces/SHOP/pages/7")
        self.assertEqual([url for url in self.asked if "/labels" in url], [])


TOKEN = "qzToken123"
PRIVATE = "/files/qzPrivate%20address.png?sig=qzSignature"
Answer = tuple[int, dict, bytes]


def answer(body: object, code: int = 200, **headers: str) -> Answer:
    return code, {name.replace("_", "-"): value for name, value in headers.items()}, json.dumps(body).encode()


class TestThroughAServer(Words):
    """The readers with their real requests, against a server on this machine."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.routes: dict[str, list[Answer]] = {}
        cls.seen: list[str] = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                cls.seen.append(self.path)
                left = next((answers for start, answers in cls.routes.items() if self.path.startswith(start)), [answer({}, 404)])
                code, headers, body = left.pop(0) if len(left) > 1 else left[0]
                self.send_response(code)
                for name, value in {"Content-Length": str(len(body)), **headers}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        cls.site = f"http://127.0.0.1:{server.server_port}"

    def setUp(self) -> None:
        super().setUp()
        self.routes.clear()
        self.seen.clear()
        self.slept = mock.Mock()
        connector_clock = mock.Mock(wraps=_http.time, sleep=self.slept)
        self.enterContext(mock.patch.object(_http, "time", connector_clock))

    def space(self, *further: Answer) -> ConfluenceConnector:
        pages = [{"id": str(n), "title": f"글 {n}", "version": {"number": 1}, "_links": {}} for n in range(3)]
        self.routes["/rest/api/content?spaceKey"] = [answer({"results": pages, "size": 3, "_links": {"next": "/rest/api/content/part?start=3"}})]
        self.routes["/rest/api/content/part"] = list(further)
        return ConfluenceConnector(base_url=self.site, token=TOKEN)

    def listed(self, conn: ConfluenceConnector) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with (mock.patch.object(connect, "make_connector", return_value=conn), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err)):
            code = connect.main(["confluence", "list", f"{self.site}/spaces/SHOP"])
        return code, out.getvalue(), err.getvalue()

    def test_a_list_with_an_empty_last_part_is_whole(self) -> None:
        code, out, _ = self.listed(self.space(answer({"results": [], "size": 0, "_links": {}})))
        self.assertEqual((code, len(json.loads(out)["units"])), (0, 3))

    def test_a_list_that_fails_in_the_middle_is_no_list(self) -> None:
        whole = json.dumps({"results": [], "_links": {}}).encode()
        for name, further, words in (
            ("a fault", answer({}, 500), "try again later"),
            ("an answer that is cut off", (200, {"Content-Length": str(len(whole) + 9)}, whole), "ended before it was whole"),
            ("no list", answer({"message": "qzWords"}), "not complete"),
            ("no object", answer([]), "not complete|not answer"),
            ("always too many requests", answer({}, 429, Retry_After="200"), "try again in 200 seconds"),
        ):
            with self.subTest(name):
                code, out, err = self.listed(self.space(further))
                self.assertEqual((code, out), (1, ""))
                self.assertRegex(err, words)
                self.assertNotRegex(err, "qz|start=3")

    def test_a_service_that_is_down_for_a_moment(self) -> None:
        code, out, _ = self.listed(self.space(answer({}, 503, Retry_After="4"), answer({"results": [], "_links": {}})))
        self.assertEqual((code, len(json.loads(out)["units"]), [call.args[0] for call in self.slept.call_args_list]), (0, 3, [4]))

    def ticket(self, content: str) -> JiraConnector:
        fields = {"summary": "환불", "updated": "u", "attachment": [{"filename": "a.png", "content": content}]}
        self.routes["/rest/api/3/issue/SHOP-7"] = [answer({"key": "SHOP-7", "fields": fields, "names": {}})]
        return JiraConnector(base_url=self.site, token=TOKEN)

    def fails(self, conn, address: str) -> str:
        """All that is said and left behind when a unit cannot be read."""
        said = io.StringIO()
        with contextlib.redirect_stderr(said), self.assertRaises((OSError, ValueError, RuntimeError)) as caught:
            self.sync(conn, address)
        files = [one for one in self.folder.rglob("*") if one.is_file()]
        self.assertEqual([one for one in files if one.suffix == ".md"], [])
        return " ".join([str(caught.exception), said.getvalue(), *map(str, files)])

    def test_a_picture_that_does_not_come_stops_the_unit_without_a_word_of_its_address(self) -> None:
        for name, given, words in (
            ("refused", answer({"secret": "qzBody"}, 403), "ask for access"),
            ("gone", answer({}, 404), "check the address"),
            ("cut off", (200, {"Content-Length": "5000"}, png()), "ended before it was whole"),
        ):
            with self.subTest(name):
                self.routes["/files/"] = [given]
                told = self.fails(self.ticket(f"{self.site}{PRIVATE}"), f"{self.site}/browse/SHOP-7")
                self.assertRegex(told, words)
                self.assertNotIn("qz", told)

    def test_an_address_in_an_answer_that_is_none(self) -> None:
        secret = self.folder / "qzLocal.png"
        secret.write_bytes(png())
        for address in (secret.as_uri(), "qzPrivate/a.png", "ftp://127.0.0.1/qzPrivate.png", "http://[qzPrivate/a.png", "data:image/png;base64,qz"):
            with self.subTest(address.split("qz")[0]):
                told = self.fails(self.ticket(address), f"{self.site}/browse/SHOP-7").replace(str(secret), "")
                self.assertIn("no web address", told)
                self.assertNotIn("qz", told)

    def test_an_attached_picture_with_a_name_of_other_letters(self) -> None:
        self.routes["/files/"] = [(200, {}, png())]
        self.sync(self.ticket(f"{self.site}/files/환불 흐름.png?a=1%20b"), f"{self.site}/browse/SHOP-7")
        self.assertEqual(urllib.parse.unquote(self.seen[-1]), "/files/환불 흐름.png?a=1 b")

    def test_a_token_that_was_pasted_with_a_line_end(self) -> None:
        for conn, address in (
            (JiraConnector(base_url=self.site, token=f"{TOKEN}\r"), f"{self.site}/browse/SHOP-7"),
            (FigmaConnector(api_base=self.site, token=f"{TOKEN}\n{TOKEN}"), f"https://www.figma.com/design/{FILE}/App?node-id=12-34"),
            (FigmaConnector(api_base=self.site, token=f"{TOKEN}‑가"), f"https://www.figma.com/design/{FILE}/App?node-id=12-34"),
        ):
            told = self.fails(conn, address)
            self.assertIn("set it again", told)
            self.assertNotIn("qz", told)
        self.assertEqual(self.seen, [])

    def test_figma_answers_403_to_a_wrong_token(self) -> None:
        self.routes["/files/"] = [answer({"status": 403, "err": "Invalid token"}, 403)]
        told = self.fails(FigmaConnector(api_base=self.site, token=TOKEN), f"https://www.figma.com/design/{FILE}/App?node-id=12-34")
        self.assertRegex(told, "403.*Figma.*wrong or expired")
        self.assertNotIn("qz", told)


if __name__ == "__main__":
    unittest.main()
