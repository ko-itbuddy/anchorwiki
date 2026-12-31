"""What pages and screens are linked with at their service is stored as relations, with the direction and the line that says so."""

from __future__ import annotations

import json
import unittest
import urllib.parse
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.connectors.confluence import ConfluenceConnector
from gungye_wiki.adapters.connectors.figma import FigmaConnector
from gungye_wiki.domain.relations import titles_in
from scripts import add_source, answer, init, pack, query
from tests import test_ticket_relations as tickets

SITE = "https://wiki.example.com"
CLOUD = "https://example.atlassian.net/wiki"
PACKS = ("confluence-wiki", "ui-design", "jira-tickets")
NOT_READ = "아직 가져오지 않음"


def to_page(title: str, space: str = "") -> str:
    where = f' ri:space-key="{space}"' if space else ""
    return f'<p><ac:link><ri:page ri:content-title="{title}"{where} /></ac:link></p>'


def to_address(address: str, text: str = "여기") -> str:
    return f'<p><a href="{address}">{text}</a></p>'


def ticket_macro(key: str) -> str:
    return f'<ac:structured-macro ac:name="jira"><ac:parameter ac:name="key">{key}</ac:parameter></ac:structured-macro>'


def click(*to: str, navigation: str = "NAVIGATE") -> list[dict]:
    return [{"trigger": {"type": "ON_CLICK"}, "actions": [{"type": "NODE", "destinationId": one, "navigation": navigation} for one in to]}]


class Wiki(tickets.Wiki):
    packs = PACKS

    def start(self) -> None:
        self.script(init, "--pack", f"packs/{self.packs[0]}")
        for name in self.packs[1:]:
            self.script(pack, "add", f"packs/{name}")
        self.script(add_source, "tickets", str(self.units), "--kind", "design")
        self.take_in()

    def page(self, number: int, title: str, body: str = "", *, parent: tuple[int, str] | None = None, space: str = "SHOP", version: int = 1) -> None:
        """A page of Data Center, with only what was asked for."""
        whole = {"space": {"key": space}, "ancestors": [{"id": "1", "title": "처음"}, {"id": str(parent[0]), "title": parent[1]}] if parent else [],
                 "body": {"storage": {"value": body}}, "metadata": {"labels": {"results": []}}, "children": {}}

        def get(url: str, headers: dict) -> dict:
            asked = {name.split(".")[0] for name in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["expand"][0].split(",")}
            return {"id": str(number), "title": title, "version": {"number": version}, **{k: v for k, v in whole.items() if k in asked}}

        ConfluenceConnector(base_url=SITE, token="fake", http_get_json=get).sync_unit(
            {"page_id": str(number)}, source_name="tickets", source_dir=str(self.units))

    def cloud_page(self, number: int, title: str, body: str = "", **more) -> None:
        def get(url: str, headers: dict) -> dict:
            if f"/pages/{number}?" not in url:
                return {"results": []}
            return {"id": str(number), "title": title, "version": {"number": 1}, "body": {"storage": {"value": body}},
                    "_links": {"webui": f"/spaces/SHOP/pages/{number}/x"}, **more}

        ConfluenceConnector(base_url=CLOUD, token="fake", http_get_json=get).sync_unit(
            {"page_id": str(number)}, source_name="tickets", source_dir=str(self.units))

    def screen(self, node: str, name: str, *children: dict, kind: str = "FRAME", version: str = "1", **more) -> FigmaConnector:
        document = {"id": node, "name": name, "type": kind, "children": list(children), **more}

        def get(url: str, headers: dict) -> dict:
            return {"images": {}} if "/images/" in url else {"version": version, "nodes": {node: {"document": document}}}

        connector = FigmaConnector(token="fake", http_get_json=get)
        connector.sync_unit(connector.parse_target(f"figma:FileKey/{node}"), source_name="tickets", source_dir=str(self.units))
        return connector

    def relations(self) -> list[tuple[str, str, str]]:
        names = {n["id"]: n["label"] for n in self.rows().table("node")}
        return sorted((names[e["src"]], e["rel"], names[e["dst"]]) for e in self.rows().table("edge"))

    def cited_lines(self, rel: str) -> list[str]:
        where = [json.loads(e["locator_json"]) for e in self.rows().table("evidence") if f"|{rel}|" in e["row_key"]]
        return [Path(self.units / one["file"]).read_text(encoding="utf-8").split("\n")[one["line"] - 1] for one in where]


class Pages(Wiki):
    def test_a_child_says_its_parent_and_the_parent_contains_it(self) -> None:
        self.page(10, "기획")
        self.page(11, "환불 기획서", parent=(10, "기획"))
        self.start()
        self.assertEqual(self.relations(), [("기획", "contains", "환불 기획서")])
        line, = self.cited_lines("contains")
        self.assertTrue(line.startswith("link_") and '"10"' in line, line)

    def test_a_link_goes_from_the_page_that_has_it_by_title_or_by_address(self) -> None:
        self.page(10, "정산 규칙")
        self.page(11, "환불 기획서", to_page("정산 규칙") + to_address(f"{SITE}/pages/viewpage.action?pageId=12"))
        self.page(12, "용어")
        self.start()
        self.assertEqual(self.relations(), [("환불 기획서", "references", "용어"), ("환불 기획서", "references", "정산 규칙")])
        self.assertTrue(all(line.startswith("link_") for line in self.cited_lines("references")))

    def test_the_same_title_in_another_space_or_site_is_another_page(self) -> None:
        self.page(10, "정산 규칙", space="PAY")
        self.page(12, "용어")
        self.page(11, "환불 기획서", to_page("정산 규칙") + to_address("https://other.example.com/pages/viewpage.action?pageId=12"))
        self.start()
        said = self.relations()
        self.assertEqual(len(said), 2)
        self.assertTrue(all(NOT_READ in dst for _, _, dst in said), said)
        self.assertTrue(any("정산 규칙" in dst for _, _, dst in said), said)

    def test_a_macro_or_an_address_of_a_ticket_leads_to_the_ticket(self) -> None:
        self.ticket("SHOP-7")
        self.page(11, "환불 기획서", ticket_macro("SHOP-7") + to_address(f"{tickets.SITE}/browse/SHOP-8") + "<p>SHOP-9 도 볼 것</p>")
        self.start()
        self.assertEqual(self.relations(), [("환불 기획서", "links_to", "[SHOP-7] 일 SHOP-7"), ("환불 기획서", "links_to", f"[SHOP-8] {NOT_READ}")])

    def test_a_ticket_of_another_service_is_not_taken_for_the_stored_one(self) -> None:
        self.ticket("SHOP-7")
        self.page(11, "환불 기획서", to_address("https://jira.other.example.com/browse/SHOP-7"))
        self.start()
        self.assertEqual(self.relations(), [("환불 기획서", "links_to", f"[SHOP-7] {NOT_READ}")])

    def test_a_link_that_is_struck_through_or_inside_code_is_none(self) -> None:
        self.page(10, "정산 규칙")
        self.page(11, "환불 기획서", f"<del>{to_page('정산 규칙')}</del>" + '<ac:structured-macro ac:name="code"><ac:plain-text-body>'
                  f"<![CDATA[{to_page('정산 규칙')}]]></ac:plain-text-body></ac:structured-macro>")
        self.start()
        self.assertEqual(self.relations(), [])

    def test_a_page_that_is_read_later_takes_the_place_of_its_name(self) -> None:
        self.page(11, "환불 기획서", to_page("정산 규칙"), parent=(9, "기획"))
        self.start()
        self.assertEqual(self.relations(), [(f"기획 ({NOT_READ})", "contains", "환불 기획서"), ("환불 기획서", "references", f"정산 규칙 ({NOT_READ})")])
        self.page(10, "정산 규칙")
        self.page(9, "기획")
        self.take_in()
        self.assertEqual(self.relations(), [("기획", "contains", "환불 기획서"), ("환불 기획서", "references", "정산 규칙")])
        self.assertEqual(len(self.rows().table("node")), 3)

    def test_what_is_read_in_another_source_takes_the_place_too(self) -> None:
        self.page(11, "환불 기획서", to_page("정산 규칙"))
        self.start()
        first, self.units = self.units, self.units.parent / "more"
        self.units.mkdir()
        self.page(10, "정산 규칙")
        self.script(add_source, "more", str(self.units), "--kind", "design")
        self.script(tickets.fetch)
        self.script(tickets.ingest, "--source", "more")
        self.script(tickets.extract, "--source", "more")
        self.units = first
        self.assertEqual(self.relations(), [("환불 기획서", "references", "정산 규칙")])
        self.assertEqual(len(self.cited_lines("references")), 1)
        self.assertEqual(len(self.rows().table("node")), 2)

    def test_a_link_that_is_taken_away_at_the_source_goes(self) -> None:
        self.page(11, "환불 기획서", to_page("정산 규칙"))
        self.start()
        self.page(11, "환불 기획서", version=2)
        self.take_in()
        self.assertEqual(self.relations(), [])
        self.assertEqual(len(self.rows().table("node")), 1)

    def test_a_page_of_the_cloud(self) -> None:
        self.cloud_page(10, "기획")
        self.cloud_page(11, "환불 기획서", to_address("/wiki/spaces/SHOP/pages/12/y") + to_page("기획"), parentId="10", parentType="page")
        self.cloud_page(12, "용어", parentId="77", parentType="folder")
        self.start()
        self.assertEqual(self.relations(), [("기획", "contains", "환불 기획서"), ("환불 기획서", "references", "기획"), ("환불 기획서", "references", "용어")])


class PagesAlone(Wiki):
    packs = ("confluence-wiki",)

    def test_a_wiki_without_tickets_keeps_the_links_between_pages(self) -> None:
        self.page(11, "환불 기획서", ticket_macro("SHOP-7") + to_page("정산 규칙"))
        self.start()
        self.assertEqual(self.relations(), [("환불 기획서", "references", f"정산 규칙 ({NOT_READ})")])


class Screens(Wiki):
    packs = ("ui-design",)

    def test_a_click_leads_from_its_screen_to_the_other(self) -> None:
        button = {"id": "1:5", "type": "TEXT", "name": "버튼", "characters": "주문하기", "interactions": click("1:2")}
        self.screen("1:1", "장바구니", {"id": "1:4", "type": "GROUP", "children": [button]})
        self.screen("1:2", "주문서")
        self.screen("1:3", "옆에 놓인 화면")
        self.start()
        self.assertEqual(self.relations(), [("장바구니", "navigates_to", "주문서")])
        line, = self.cited_lines("navigates_to")
        self.assertIn("주문하기", line)

    def test_only_what_opens_another_screen_counts(self) -> None:
        self.screen(
            "1:1", "장바구니",
            {"id": "1:5", "type": "FRAME", "interactions": click("1:2", navigation="SCROLL_TO") + click("1:2", navigation="CHANGE_TO") + click("1:1")},
            {"id": "1:6", "type": "FRAME", "visible": False, "interactions": click("1:2")},
            {"id": "1:7", "type": "FRAME", "interactions": [{"trigger": None, "actions": [{"type": "BACK"}, {"type": "URL", "url": "https://example.com"}]}]})
        self.screen("1:2", "주문서")
        self.start()
        self.assertEqual(self.relations(), [])

    def test_an_overlay_a_condition_and_the_older_field_lead_on(self) -> None:
        condition = [{"trigger": {"type": "ON_CLICK"}, "actions": [{"type": "CONDITIONAL", "conditionalBlocks": [{"actions": click("1:3")[0]["actions"]}]}]}]
        self.screen("1:1", "장바구니", {"id": "1:5", "type": "FRAME", "interactions": click("1:2", navigation="OVERLAY")},
                    {"id": "1:6", "type": "FRAME", "interactions": condition}, {"id": "1:7", "type": "FRAME", "transitionNodeID": "1:4"})
        for node, name in (("1:2", "쿠폰 창"), ("1:3", "로그인"), ("1:4", "주문서")):
            self.screen(node, name)
        self.start()
        self.assertEqual({dst for _, _, dst in self.relations()}, {"쿠폰 창", "로그인", "주문서"})

    def test_a_screen_that_was_not_read_is_named_by_its_number(self) -> None:
        self.screen("1:1", "장바구니", {"id": "1:5", "type": "FRAME", "interactions": click("1:2")})
        self.start()
        self.assertEqual(self.relations(), [("장바구니", "navigates_to", f"화면 1:2 ({NOT_READ})")])
        self.screen("1:2", "주문서")
        self.take_in()
        self.assertEqual(self.relations(), [("장바구니", "navigates_to", "주문서")])

    def test_a_section_says_how_many_moves_belong_to_its_screens(self) -> None:
        inner = {"id": "1:5", "type": "FRAME", "name": "장바구니", "interactions": click("1:2")}
        connector = self.screen("1:1", "주문 묶음", inner, kind="SECTION")
        self.assertTrue(any("화면 이동 1개" in one for one in connector.left_out), connector.left_out)
        self.start()
        self.assertEqual(self.relations(), [])


class Titles(unittest.TestCase):
    LABELS = {"a": "기획", "b": "환불 기획", "c": "주문서"}

    def test_a_whole_title_in_a_question_about_links_names_the_thing(self) -> None:
        self.assertEqual(titles_in("주문서에서 어디로 가?", self.LABELS), {"c": "주문서"})
        self.assertEqual(titles_in("환불 기획과 이어진 티켓은?", self.LABELS), {"b": "환불 기획"})
        self.assertEqual(titles_in("What is linked to 환불 기획?", self.LABELS), {"b": "환불 기획"})

    def test_a_part_of_a_word_or_a_question_about_something_else_names_nothing(self) -> None:
        self.assertEqual(titles_in("기획서와 이어진 티켓은?", self.LABELS), {})
        self.assertEqual(titles_in("환불 기획은 누가 정했어?", self.LABELS), {})
        self.assertEqual(titles_in("다음 이동 어때?", {"a": "다음 이동"}), {})


class Asked(Wiki):
    def test_the_next_screen_stands_behind_an_arrow(self) -> None:
        self.screen("1:1", "장바구니", {"id": "1:5", "type": "TEXT", "characters": "주문하기", "interactions": click("1:2")})
        self.screen("1:2", "주문서")
        self.start()
        self.assertIn("장바구니 → 주문서", self.script(query, "장바구니 화면 다음은 뭐야?"))
        told = self.script(answer, "장바구니 화면 다음은 뭐야?")
        self.assertRegex(told, r"장바구니 → 주문서.*tickets:")
        self.assertIn("주문하기", told)
        self.assertIn("장바구니 → 주문서", self.script(answer, "주문서 화면 이전은 뭐야?"))

    def test_the_tickets_and_pages_of_a_page_stand_behind_arrows(self) -> None:
        self.ticket("SHOP-7")
        self.page(10, "기획")
        self.page(11, "환불 기획서", ticket_macro("SHOP-7") + to_page("정산 규칙"), parent=(10, "기획"))
        self.start()
        for script in (query, answer):
            told = self.script(script, "환불 기획서와 이어진 티켓은?")
            for arrow in ("환불 기획서 → [SHOP-7] 일 SHOP-7", f"환불 기획서 → 정산 규칙 ({NOT_READ})", "기획 → 환불 기획서"):
                self.assertIn(arrow, told)
        self.assertIn("환불 기획서 → [SHOP-7] 일 SHOP-7", self.script(answer, "SHOP-7 과 이어진 기획서는?"))


if __name__ == "__main__":
    unittest.main()
