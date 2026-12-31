"""One wiki with all five packs answers questions that cross the fields, each step with its evidence. All content is invented."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
import urllib.parse
from pathlib import Path

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.adapters.connectors.confluence import ConfluenceConnector
from gungye_wiki.adapters.connectors.figma import FigmaConnector
from gungye_wiki.adapters.connectors.jira import JiraConnector
from scripts import add_source, answer, build, extract, fetch, ingest, init, pack, query, record
from tests import sourced
from tests.test_map_kb import commit, git, run

PACKS = ("code-repo", "jira-tickets", "confluence-wiki", "ui-design", "policy-docs")
FUNCTION, ARTICLE, RULE = "fn.app/rent/refund.py::refund_deposit", "art.deposit.제1조", "rule.refund-after-return"
TICKET, PAGE, SCREEN = "ticket.jira-bike-7", "page.confluence-10", "screen.1-2-819405d8"
DECISION, MINUTES = "decision.deposit-days", "minutes:deposit-days.md:보증금 회의 > 돌려주는 날"
CODE = "def refund_deposit(rental_id):\n    return rental_id\n"
LAW = "# Deposit rules\neffective_from: 2026-01-01\nversion: v1\n\n## 제1조 (보증금 환불)\n반납한 자전거의 보증금은 사흘 안에 돌려준다.\n"
NOTES = "# 보증금 회의\n\n## 돌려주는 날\n\n보증금은 반납하고 사흘 안에 돌려준다. 운영 팀장이 정했다.\n"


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
    """The wiki is made once by the commands that people use; every question only reads it."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp()).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        cls.kb = str(cls.tmp / "kb")
        cls.take_in()
        cls.join_the_fields()

    @classmethod
    def script(cls, script, *args: str) -> str:
        code, out, err = run(script.main, *args, "--kb", cls.kb)
        if code:
            raise AssertionError(out + err)
        return out

    @classmethod
    def repository(cls, name: str, file: str, text: str) -> str:
        folder = cls.tmp / name
        folder.mkdir()
        git(folder, "init", "-b", "main")
        commit(folder, {file: text})
        return str(folder)

    @classmethod
    def record(cls, table: str, row: dict, *places: str) -> None:
        said = json.dumps({**row, "origin": "agent", "confidence": "heuristic"}, ensure_ascii=False)
        cls.script(record, table, "--json", said, *(word for place in places for word in ("--evidence", place)))

    @classmethod
    def take_in(cls) -> None:
        cls.script(init, "--pack", f"packs/{PACKS[0]}")
        for name in PACKS[1:]:
            cls.script(pack, "add", f"packs/{name}")
        sources = [("app", cls.repository("code", "rent/refund.py", CODE), "code")]
        for name, save in (("tickets", save_ticket), ("pages", save_page), ("screens", save_screen)):
            (cls.tmp / name).mkdir()
            save(str(cls.tmp / name))
            sources.append((name, str(cls.tmp / name), "design"))
        sources.append(("rules", cls.repository("rules", "deposit.md", LAW), "law"))
        sources.append(("minutes", cls.repository("minutes", "deposit-days.md", NOTES), "doc"))
        for name, folder, kind in sources:
            cls.script(add_source, name, folder, "--kind", kind)
        cls.script(fetch)
        for name, _, _ in sources:
            cls.script(ingest, "--source", name)
            cls.script(extract, "--source", name)
        cls.script(build)

    @classmethod
    def join_the_fields(cls) -> None:
        cls.record("edge", {"src": TICKET, "rel": "changes", "dst": FUNCTION}, "tickets:BIKE-7", "app:rent/refund.py:1-2")
        cls.record("edge", {"src": FUNCTION, "rel": "draws", "dst": SCREEN}, "app:rent/refund.py:1-2", "screens:1-2-819405d8")
        cls.record("node", {"id": RULE, "type": "spec_rule", "label": "반납 확인 뒤 환불", "summary": "", "attrs_json": "{}"}, "pages:confluence-10")
        cls.record("edge", {"src": PAGE, "rel": "contains", "dst": RULE}, "pages:confluence-10")
        cls.record("edge", {"src": RULE, "rel": "specifies", "dst": FUNCTION}, "pages:confluence-10")
        article = sourced.of_gap(cls.kb, ARTICLE)[1]  # a regulation is cited by the place that was read from it
        cls.record("edge", {"src": FUNCTION, "rel": "implements", "dst": ARTICLE}, article, "app:rent/refund.py:1-2")
        cls.record("edge", {"src": SCREEN, "rel": "implements", "dst": ARTICLE}, "screens:1-2-819405d8", article)
        decided = json.dumps({"state": "valid", "decided_on": "2026-01-02", "decided_by": "운영 팀장"}, ensure_ascii=False)
        cls.record("node", {"id": DECISION, "type": "decision", "label": "보증금 반환 기한", "summary": "사흘 안에 돌려준다", "attrs_json": decided}, MINUTES)
        for touched in (FUNCTION, SCREEN, TICKET):
            cls.record("edge", {"src": DECISION, "rel": "decides", "dst": touched}, MINUTES)
        cls.script(build)

    def test_one_question_reaches_every_field_with_its_evidence(self) -> None:
        answer = self.script(query, "refund_deposit 을 바꾸면 어떤 티켓, 문서, 화면, 정책을 같이 봐야 하나?")
        for reached in (TICKET, RULE, SCREEN, ARTICLE):
            self.assertIn(reached, answer)
        for place in ("app:rent/refund.py:1-2", "jira:BIKE-7", "confluence:10", "figma:FileKey/1:2", "Deposit rules 제1조"):
            self.assertIn(place, answer)

    def lists(self, question: str) -> tuple[list[str], list[str]]:
        """What answer.py and query.py list of what was named, line by line."""
        said, found = self.script(answer, question), self.script(query, question)
        return (said.partition("## 1a.")[2].partition("## 2.")[0].splitlines(), found.partition("[relations]")[2].partition("\n[")[0].splitlines())

    def answered(self, question: str, head: tuple[str, str], *steps: tuple[str, ...], lists: int = 1) -> None:
        """Only the relation that was asked for is written out, and each step names its evidence."""
        for lines, name in zip(self.lists(question), head):
            heads = [line for line in lines if " * " in line or " *` " in line]
            self.assertEqual(len(heads), lists, (question, lines))
            self.assertIn(name, heads[0])
            under = [line for line in lines[lines.index(heads[0]) + 1:] if line.startswith("    - ")]
            self.assertEqual(len(under), len(steps), (question, under))
            for step in steps:
                self.assertTrue(any(all(part in line for part in step) for line in under), (question, step, under))

    def test_which_function_did_this_ticket_change(self) -> None:
        for question in ("BIKE-7 이 바꾼 함수는?", "which function did BIKE-7 change?", "which function was changed by BIKE-7?"):
            self.answered(question, ("이 티켓이 바꾸는 대상", "changes (changes)"), (FUNCTION, "jira:BIKE-7", "app:rent/refund.py:1-2"))

    def test_which_policy_does_this_screen_keep(self) -> None:
        for question in ("보증금 환불 화면이 지키는 정책은?", "which policy does screen.1-2-819405d8 keep?"):
            self.answered(question, ("이것이 구현하는 규칙", "implements (implements)"), (ARTICLE, "figma:FileKey/1:2", "Deposit rules 제1조"))

    def test_what_does_this_decision_touch(self) -> None:
        place = "deposit-days.md#보증금 회의 > 돌려주는 날"
        for question in ("보증금 반환 기한 결정이 건드리는 곳은?", "what does decision.deposit-days touch?"):
            self.answered(question, ("이 결정이 정한 대상", "decides (decides)"), *((touched, place) for touched in (FUNCTION, SCREEN, TICKET)))

    def test_the_same_relations_from_their_other_ends(self) -> None:
        self.answered("refund_deposit 을 바꾼 티켓은?", ("이것을 바꾸는 티켓", "changed by (changes)"), (TICKET, "jira:BIKE-7", "app:rent/refund.py:1-2"))
        self.answered("refund_deposit 은 누가 정했어?", ("이것을 정한 결정", "decided by (decides)"),
                      (DECISION, "deposit-days.md"), (RULE, "confluence:10"), lists=2)  # a rule says it too
        self.answered(f"{ARTICLE} 을 지키는 곳은?", ("이 규칙을 구현하는 곳", "implemented in (implements)"),
                      (FUNCTION, "app:rent/refund.py:1-2"), (SCREEN, "figma:FileKey/1:2"))


if __name__ == "__main__":
    unittest.main()
