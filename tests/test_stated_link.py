"""The link that a document gives under a heading: what the document says, shown beside what is cited there."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.application.stated_links_uc import stated_links  # noqa: E402
from gungye_wiki.domain.stated_link import link_of  # noqa: E402
from scripts import answer, query  # noqa: E402
from test_doc_search import DocKbCase  # noqa: E402

PAGE = "https://wiki.example.com/pages/12"
NOTES = f"""# 회의 정리

원본: https://wiki.example.com/top

## 환불 규칙

원본: {PAGE}

환불은 열흘 안에 신청한다.

## 배송 규칙

배송은 사흘 걸린다.

## 포장 규칙

원본: https://wiki.example.com/a

링크: https://wiki.example.com/b

포장은 두 겹으로 한다.

## 공지

원본: https://wiki.example.com/first

점검은 월요일에 한다.

## 공지

교육은 수요일에 한다.
"""


def of(*paragraphs: str) -> str:
    return link_of(list(enumerate(paragraphs, start=1)))


class LinkTest(unittest.TestCase):
    def test_every_label_and_the_ways_to_write_it(self) -> None:
        for label in ("원본", "출처", "링크", "Source", "Original", "Link", "SOURCE"):
            self.assertEqual(of(f"{label}: {PAGE}"), PAGE, label)
        for line in (f"- 원본: {PAGE}", f"> 출처 : <{PAGE}>", f"**원본:** {PAGE}", f"**원본**: [회의록]({PAGE})", f"원본：{PAGE}.", f"* Link: [{PAGE}]({PAGE})", f"앞줄\n원본: {PAGE}\n뒷줄"):
            self.assertEqual(of("앞 문단", line), PAGE, line)

    def test_what_is_no_statement_of_a_link(self) -> None:
        for line in (PAGE, f"자세한 것은 {PAGE}", f"원본 문서는 원본: {PAGE}", f"Sources: {PAGE}", "원본: 회의록 12쪽", "원본: ftp://a.example.com/x", "원본: javascript:alert(1)",
                     "원본: //wiki.example.com", f"<!-- 원본: {PAGE} -->", f"```\n원본: {PAGE}\n```", "원본: https://", "원본:"):
            self.assertEqual(of(line), "", line)
        self.assertEqual(of("```", f"원본: {PAGE}", "```"), "", "a block of code over several paragraphs")

    def test_one_address_or_none(self) -> None:
        self.assertEqual(of(f"원본: {PAGE}", f"출처: {PAGE}"), PAGE)
        for lines in ((f"원본: {PAGE}", "출처: https://b.example.com/x"), (f"원본: {PAGE} https://b.example.com/x",), (f"원본: [{PAGE}](https://b.example.com/x)",)):
            self.assertEqual(of(*lines), "", lines)

    def test_an_address_with_a_login_or_a_key_is_not_shown_and_leaves_no_other(self) -> None:
        for bad in ("https://me:pw" + "@a.example.com/x", "https://me@a.example.com/x", "https://a.example.com/x?access_token=" + "Ab3" * 12, "https://a.example.com/x?pass" + "word=hunter2hunter2"):
            self.assertEqual(of(f"원본: {bad}"), "")
            self.assertEqual(of(f"원본: {bad}", f"출처: {PAGE}"), "")

    def test_an_address_cannot_break_the_table(self) -> None:
        for bad in ("https://a.example.com/x|y", "https://a.example.com/x`y", 'https://a.example.com/x"y', "https://a.example.com/x_(y)", "https://a.example.com\\@b.example.com/"):
            self.assertEqual(of(f"원본: {bad}"), "", bad)

    def test_two_headings_of_one_name_have_none(self) -> None:
        self.assertEqual(link_of([(1, f"원본: {PAGE}"), (2, "가"), (1, "나")]), "")


class PlacesTest(unittest.TestCase):
    """Evidence of a row about a document is read as a passage is; what has changed gives nothing."""

    @staticmethod
    def row(paragraph: int, *, section: str = "환불 규칙", source: str = "docs", doc: str = "notes.md", **more: object) -> dict:
        return {"source": source, "locator_json": json.dumps({"doc_id": doc, "section": section, "paragraph": paragraph}, ensure_ascii=False), "anchor_json": "{}", **more}

    def links(self, cited: dict, drift: dict | None = None) -> dict:
        chunks = [self.row(1, chunk_id="c1", text=f"원본: {PAGE}"), self.row(2, chunk_id="c2", text="열흘 안에 신청한다.")]
        return stated_links([{"row_key": "node:rule.refund", "seq": 1, **cited}], chunks, drift or {})

    def test_evidence_of_a_row_gets_the_link_of_its_heading(self) -> None:
        self.assertEqual(self.links(self.row(2)), {("node:rule.refund", 1): PAGE})

    def test_not_for_another_place_or_a_checked_origin(self) -> None:
        for other in (self.row(2, section="배송 규칙"), self.row(2, source="other"), self.row(2, doc="old/notes.md"), self.row(2, doc="notes"),
                      self.row(2, anchor_json=json.dumps({"origin_url": "https://jira.example.com/browse/A-1"})),
                      {"source": "docs", "locator_json": '{"path": "a.py", "line": 1}', "anchor_json": "{}"}):
            self.assertEqual(self.links(other), {}, other)

    def test_nothing_where_the_original_has_changed(self) -> None:
        for changed in (("node:rule.refund", 1), ("c1", 0), ("c2", 0)):
            self.assertEqual(self.links(self.row(2), {changed: "changed"}), {}, changed)


class AnswerTest(DocKbCase):
    TEXTS = {"notes.md": NOTES}

    def pin(self, question: str) -> dict:
        return next(f["evidence"][0] for f in self.facts(question) if question.split()[0] in f["evidence"][0]["excerpt"])

    def test_the_link_of_the_heading_stands_beside_what_is_cited_below_it(self) -> None:
        pin = self.pin("환불은 신청한다")
        self.assertEqual((pin["stated_url"], pin["origin_url"]), (PAGE, ""))
        table = self.ask(answer, "환불은 신청한다")
        self.assertIn(f"| [문서에 적힌 링크]({PAGE}) (확인 안 함) |", table)
        self.assertNotIn(f"[원본]({PAGE})", table)
        self.assertIn(f"link given in the document, not checked: {PAGE}", self.ask(query, "환불은 신청한다"))

    def test_no_link_of_another_heading_and_none_of_two(self) -> None:
        for question in ("배송은 걸린다", "포장은 한다", "교육은 한다", "점검은 한다"):
            with self.subTest(question):
                self.assertEqual(self.pin(question)["stated_url"], "")
        self.assertNotIn("문서에 적힌 링크", self.ask(answer, "배송은 걸린다"))

    def test_an_answer_with_such_a_link_still_passes_its_own_check(self) -> None:
        packet = json.loads(self.ask(answer, "환불은 신청한다", "--format", "json"))
        self.assertTrue(packet["facts"])


if __name__ == "__main__":
    unittest.main()
