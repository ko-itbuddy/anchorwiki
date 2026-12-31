"""One-hop evidence and Korean worklog queries on synthetic data."""

from __future__ import annotations

import json
import unittest
from dataclasses import replace
from unittest.mock import Mock

from gungye_wiki.application.linked_uc import linked_evidence
from gungye_wiki.domain.alignment import content_words
from gungye_wiki.domain.disclosure import PEER_KIND, Peer
from gungye_wiki.domain.korean_stem import negated_terms, search_text
from gungye_wiki.domain.links import Link
from gungye_wiki.domain.peer_items import PeerItem, PeerReading
from tests.test_fresh_read import GitKBCase


# action, recorded expression, synonym, English term
WORKLOG = (
    ("배포", "배포", "출시", "deploy"),
    ("삭제", "종료", "삭제", "terminate"),
    ("복구", "복구", "복원", "restore"),
    ("검증", "검증", "확인", "verify"),
    ("이관", "이관", "이동", "transfer"),
    ("발급", "발급", "교부", "issue"),
    ("정산", "정산", "결산", "settle"),
    ("보관", "보관", "저장", "archive"),
    ("재전송", "", "재발송", "resend"),
    ("압축", "", "축소", "compress"),
)


def _worklog_queries() -> list[tuple[str, str]]:
    return [
        (question, recorded)
        for verb, recorded, alias, english in WORKLOG
        for question in (f"{verb}했다", f"{alias}하기로", f"{english} {verb}된", f"어떻게 {verb}했던 거 방법")
    ]


def _top_one(normalized: bool) -> tuple[int, int]:
    aliases = {name: recorded for verb, recorded, alias, english in WORKLOG if recorded for name in (verb, alias, english)}
    recorded_names = tuple(name for _, name, _, _ in WORKLOG if name)
    correct, false_positive = 0, 0
    for question, expected in _worklog_queries():
        words = content_words(search_text(question) if normalized else question)
        expanded = {aliases.get(word, word) for word in words}
        found = next((name for name in recorded_names if expanded == {name}), "")
        correct += bool(expected) and found == expected
        false_positive += bool(found) and not expected
    return correct, false_positive


class KoreanWorklogTest(unittest.TestCase):
    def test_worklog_top_one_and_unrecorded_questions(self) -> None:
        baseline = _top_one(False)
        changed = _top_one(True)
        self.assertEqual(len(_worklog_queries()), 40)
        self.assertGreater(changed[0], baseline[0])
        self.assertEqual(changed, (32, 0))

    def test_short_and_long_negation(self) -> None:
        self.assertEqual(negated_terms("삭제하지 않기로 했다"), {"삭제"})
        self.assertEqual(negated_terms("안 삭제했다"), {"삭제"})
        self.assertEqual(search_text("어떻게 삭제했던 거 방법"), "삭제")


class StemmedFactTest(GitKBCase):
    def test_stem_note_requires_a_matching_fact(self) -> None:
        self.register()
        row = {
            "id": "rule.restore", "type": "policy_rule", "label": "복구", "summary": "백업을 확인한다.",
            "confidence": "heuristic", "origin": "agent",
            "attrs_json": json.dumps({"doc_id": "guide.md", "section": "Refund rule"}),
        }
        self.ok("record", "node", "--json", json.dumps(row), "--evidence", "guide:guide.md:Refund rule")
        self.ok("build")
        for question, expected in (("복구했다", True), ("복구", False), ("압축했다", False)):
            with self.subTest(question=question):
                result = json.loads(self.ok("answer", question, "--json", "--offline"))
                self.assertEqual(any("rule.restore" in str(fact) for fact in result["facts"]), question != "압축했다")
                notes = [line for line in result["about"] if " → " in line and line.endswith("로 찾음")]
                self.assertEqual(notes, ["복구했다 → 복구로 찾음"] if expected else [])


class CrossWikiTest(unittest.TestCase):
    def test_follow_once_and_never_verify_changed_or_unreadable_evidence(self) -> None:
        link = Link("local", "see_also", "peer", "peer-item", "concept", "old name", "", "abc", "", "peer-id", "confirmed")
        peer = Peer("peer", "peer-id")
        item = PeerItem("peer-item", "concept", "their name", "their statement", "{}", "confirmed", "", False, "abc", (
            {"source": "manual", "kind": "doc", "locator_json": '{"doc_id":"guide.md","line":7}'},
            {"source": "next-peer", "kind": "kb", "locator_json": '{"item":"another"}'},
        ))
        sources = {"manual": {"kind": "doc"}, "next-peer": {"kind": PEER_KIND}}
        reader = Mock()
        opened = Mock()
        reading = PeerReading(peer, {item.id: item}, sources)
        for problem, replacement, listed, expected in (
            ("", item, True, ("same", True)),
            ("source is unchecked here", item, True, ("unchecked", False)),
            ("not checked", replace(item, sha256="different"), True, ("changed", False)),
            ("unreadable", item, False, None),
            ("", None, True, None),
        ):
            with self.subTest(problem=problem, expected=expected):
                reader.read.return_value = replace(reading, peer=replace(peer, listed=listed),
                                                   items={item.id: replacement} if replacement else {})
                with unittest.mock.patch("gungye_wiki.application.links_uc.originals_problem", return_value=problem):
                    shown, more = linked_evidence([], [link], ["local"], reader, opened, {link.row_key})
                self.assertEqual(more, 0)
                evidence = shown[0].get("evidence", [])
                if expected is None:
                    self.assertFalse(evidence)
                else:
                    self.assertEqual(shown[0]["claimed"], "confirmed")
                    self.assertEqual(len(evidence), 1)
                    self.assertEqual((evidence[0]["drift_status"], evidence[0]["verified"]), expected)
                    self.assertEqual(evidence[0]["kb"], "peer")
