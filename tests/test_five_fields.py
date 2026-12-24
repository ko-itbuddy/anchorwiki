"""One wiki with all five packs answers one question that crosses the fields. All content is invented."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
import urllib.parse
from pathlib import Path

import tests  # noqa: F401  (settings of the test run)
from kagkit.adapters.connectors.confluence import ConfluenceConnector
from kagkit.adapters.connectors.figma import FigmaConnector
from kagkit.adapters.connectors.jira import JiraConnector
from scripts import add_source, build, extract, fetch, ingest, init, pack, query, record
from tests import sourced
from tests.test_map_kb import commit, git, run

PACKS = ("code-repo", "jira-tickets", "confluence-wiki", "ui-design", "policy-docs")
FUNCTION, ARTICLE, RULE = "fn.app/rent/refund.py::refund_deposit", "art.deposit.제1조", "rule.refund-after-return"
TICKET, PAGE, SCREEN = "ticket.jira-bike-7", "page.confluence-10", "screen.1-2-819405d8"
CODE = "def refund_deposit(rental_id):\n    return rental_id\n"
LAW = "# Deposit rules\neffective_from: 2026-01-01\nversion: v1\n\n## 제1조 (보증금 환불)\n반납한 자전거의 보증금은 사흘 안에 돌려준다.\n"


def save_ticket(folder: str) -> None:
    fields = {"summary": "보증금 환불이 늦다: refund_deposit", "updated": "2026-01-01T00:00:00.000+0000", "issuelinks": [],
              "status": {"name": "To Do", "statusCategory": {"key": "new"}}}

    def get(url: str, headers: dict) -> dict:
        wanted = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["fields"][0].split(",")
        return {"key": "BIKE-7", "fields": {name: value for name, value in fields.items() if name in wanted}}

    JiraConnector(base_url="https://tickets.example.com", token="fake", http_get_json=get).sync_unit(
        {"ticket_key": "BIKE-7"}, source_name="tickets", source_dir=folder)


def save_page(folder: str) -> None:
    def get(url: str, headers: dict) -> dict:
        return {"id": "10", "title": "보증금 환불 기획", "version": {"number": 1}, "space": {"key": "BIKE"}, "ancestors": [],
                "body": {"storage": {"value": "<p>반납 확인이 끝나면 보증금을 환불한다.</p>"}}, "metadata": {"labels": {"results": []}}, "children": {}}

    ConfluenceConnector(base_url="https://wiki.example.com", token="fake", http_get_json=get).sync_unit(
        {"page_id": "10"}, source_name="pages", source_dir=folder)


def save_screen(folder: str) -> None:
    frame = {"id": "1:2", "name": "보증금 환불 화면", "type": "FRAME", "children": []}

    def get(url: str, headers: dict) -> dict:
        return {"images": {}} if "/images/" in url else {"version": "1", "nodes": {"1:2": {"document": frame}}}

    figma = FigmaConnector(token="fake", http_get_json=get)
    figma.sync_unit(figma.parse_target("figma:FileKey/1:2"), source_name="screens", source_dir=folder)


class FiveFields(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.kb = str(self.tmp / "kb")

    def script(self, script, *args: str) -> str:
        code, out, err = run(script.main, *args, "--kb", self.kb)
        self.assertEqual(code, 0, out + err)
        return out

    def repository(self, name: str, file: str, text: str) -> str:
        folder = self.tmp / name
        folder.mkdir()
        git(folder, "init", "-b", "main")
        commit(folder, {file: text})
        return str(folder)

    def record(self, table: str, row: dict, *places: str) -> None:
        said = json.dumps({**row, "origin": "agent", "confidence": "heuristic"}, ensure_ascii=False)
        self.script(record, table, "--json", said, *(word for place in places for word in ("--evidence", place)))

    def take_in(self) -> None:
        self.script(init, "--pack", f"packs/{PACKS[0]}")
        for name in PACKS[1:]:
            self.script(pack, "add", f"packs/{name}")
        sources = [("app", self.repository("code", "rent/refund.py", CODE), "code")]
        for name, save in (("tickets", save_ticket), ("pages", save_page), ("screens", save_screen)):
            (self.tmp / name).mkdir()
            save(str(self.tmp / name))
            sources.append((name, str(self.tmp / name), "design"))
        sources.append(("rules", self.repository("rules", "deposit.md", LAW), "law"))
        for name, folder, kind in sources:
            self.script(add_source, name, folder, "--kind", kind)
        self.script(fetch)
        for name, _, _ in sources:
            self.script(ingest, "--source", name)
            self.script(extract, "--source", name)
        self.script(build)

    def join_the_fields(self) -> None:
        self.record("edge", {"src": TICKET, "rel": "changes", "dst": FUNCTION}, "tickets:BIKE-7")
        self.record("edge", {"src": FUNCTION, "rel": "draws", "dst": SCREEN}, "app:rent/refund.py:1-2", "screens:1-2-819405d8")
        self.record("node", {"id": RULE, "type": "spec_rule", "label": "반납 확인 뒤 환불", "summary": "", "attrs_json": "{}"}, "pages:confluence-10")
        self.record("edge", {"src": PAGE, "rel": "contains", "dst": RULE}, "pages:confluence-10")
        self.record("edge", {"src": RULE, "rel": "specifies", "dst": FUNCTION}, "pages:confluence-10")
        article = sourced.of_gap(self.kb, ARTICLE)[1]  # a regulation is cited by the place that was read from it
        self.record("edge", {"src": FUNCTION, "rel": "implements", "dst": ARTICLE}, article, "app:rent/refund.py:1-2")
        self.script(build)

    def test_one_question_reaches_every_field_with_its_evidence(self) -> None:
        self.take_in()
        self.join_the_fields()
        answer = self.script(query, "refund_deposit 을 바꾸면 어떤 티켓, 문서, 화면, 정책을 같이 봐야 하나?")
        for reached in (TICKET, RULE, SCREEN, ARTICLE):
            self.assertIn(reached, answer)
        for place in ("app:rent/refund.py:1-2", "jira:BIKE-7", "confluence:10", "figma:FileKey/1:2", "Deposit rules 제1조"):
            self.assertIn(place, answer)


if __name__ == "__main__":
    unittest.main()
