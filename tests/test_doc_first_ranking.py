"""Independent development and held-out sets for document ranking."""

from __future__ import annotations

import json
import unittest
from dataclasses import dataclass

from gungye_wiki.application.query_uc import DOC_FIRST, _NO_GUIDE, passage_rank
from gungye_wiki.domain.alignment import content_words
from gungye_wiki.domain.answer_schema import build_answer_packet
from gungye_wiki.domain.decision import OPEN
from gungye_wiki.domain.documents import DOCUMENT
from gungye_wiki.domain.korean_stem import search_text
from tests.test_fresh_read import GitKBCase, commit_push


@dataclass(frozen=True)
class Topic:
    words: str
    in_heading: bool
    recorded: bool = True


DEV = (
    Topic("refund window", True), Topic("coupon expiry", True), Topic("inventory reserve", False),
    Topic("stock transfer", True), Topic("catalog image", False), Topic("delivery address", True),
    Topic("receipt resend", True), Topic("price rounding", True), Topic("payment retry", False),
    Topic("purchase limit", True), Topic("weight conversion", True), Topic("backorder notice", True),
    Topic("store pickup", False), Topic("gift message", True),
    Topic("yacht rental", False, False), Topic("coupon anniversary", False, False),
    Topic("inventory donation", False, False), Topic("receipt embossing", False, False),
    Topic("payment oyster", False, False), Topic("delivery parachute", False, False),
)
HELD_OUT = (
    Topic("request tracing", True), Topic("audit retention", True), Topic("archive restore", False),
    Topic("session renewal", True), Topic("password reset", False), Topic("tenant isolation", True),
    Topic("export checksum", True), Topic("directory mapping", True), Topic("policy approval", False),
    Topic("service failover", True), Topic("certificate rotation", True), Topic("job timeout", True),
    Topic("migration dryrun", False),
    Topic("request embroidery", False, False), Topic("audit lighthouse", False, False),
    Topic("archive musical", False, False), Topic("session lantern", False, False),
    Topic("export alpaca", False, False), Topic("service sandcastle", False, False),
    Topic("job violin", False, False),
)


def _candidates(topic: Topic) -> list[dict]:
    shared = topic.words.split()[0]
    distractors = [
        {"chunk_id": f"code-{n}", "doc": False, "locator_json": json.dumps({"path": f"fixture{n}.py"}),
         "text": f"{topic.words if topic.recorded else shared} " * 3, "body_score": 6 if topic.recorded else 1}
        for n in range(4)
    ]
    guide = {"chunk_id": "guide", "doc": True, "locator_json": json.dumps({"section": topic.words if topic.in_heading else "Reference notes"}),
             "text": topic.words if topic.recorded else shared, "body_score": 2 if topic.recorded else 1}
    return [*distractors, guide]


def _measure(dataset: tuple[Topic, ...], *, title_first: bool) -> tuple[int, int]:
    recall, false_positive = 0, 0
    for topic in dataset:
        terms = set(content_words(search_text(topic.words)))
        hits = [row for row in _candidates(topic)
                if terms <= set(content_words(row["text"] + " " + json.loads(row["locator_json"]).get("section", "")))]
        hits.sort(key=lambda row: passage_rank(row, terms, set(), row["doc"]) if title_first else (False, row["body_score"]), reverse=True)
        recall += topic.recorded and any(row["chunk_id"] == "guide" for row in hits[:3])
        false_positive += not topic.recorded and bool(hits)
    return recall, false_positive


class DocFirstRankingTest(unittest.TestCase):
    def test_recorded_rows_precede_documents_in_the_same_tier(self) -> None:
        doc = {"id": "doc", "type": DOCUMENT, "document_first": True}
        confirmed_doc = {"id": "confirmed_doc", "type": DOCUMENT, "confidence": "confirmed", "document_first": True}
        plain_doc = {"id": "plain_doc", "type": DOCUMENT}
        policy = {"id": "policy", "type": "policy_rule"}
        confirmed = {"id": "confirmed", "type": "requirement", "confidence": "confirmed"}
        code = {"id": "code", "type": "function"}
        opened = {"id": "open", "type": "decision"}
        decisions = {"open": {"state": OPEN, "problem": ""}}
        evidence = {"node:code": [{"source": "app", "kind": "code", "locator_json": "{}", "anchor_json": "{}"}]}
        chunk = {"chunk_id": "passage", "source": "guide", "text": "Refund window", "beside": True, "document_first": True}
        beside_chunk = {"chunk_id": "beside", "source": "guide", "text": "Policy detail", "beside": True}
        for rows, passages, expected in (
            ([doc, policy, confirmed], [], ["policy", "confirmed", "doc"]),
            ([doc, code, policy], [], ["policy", "doc", "code"]),
            ([opened, doc, code, policy], [], ["policy", "doc", "code", "open"]),
            ([opened, code, policy], [chunk], ["policy", "passage", "code", "open"]),
            ([doc, confirmed_doc], [], ["confirmed_doc", "doc"]),
            ([code, plain_doc], [], ["code", "plain_doc"]),
            ([doc, policy], [beside_chunk], ["policy", "beside", "doc"]),
            ([doc, code, policy], [chunk, beside_chunk], ["policy", "beside", "doc", "passage", "code"]),
        ):
            with self.subTest(expected=expected):
                packet = build_answer_packet(
                    question="How do refunds work?", kb="shop",
                    bundle={"rows": {"kind": "nodes", "items": rows},
                            "passages": {"kind": "chunks", "items": passages}},
                    ev_by_key=evidence, adapter_by_kind={"doc": "doc", "code": "code"},
                    source_kind_by_name={"guide": "doc"}, decisions=decisions,
                )
                self.assertEqual([fact.id for fact in packet.facts], expected)

    def test_both_evaluation_sets(self) -> None:
        for dataset in (DEV, HELD_OUT):
            with self.subTest(first=dataset[0].words):
                baseline = _measure(dataset, title_first=False)
                changed = _measure(dataset, title_first=True)
                self.assertEqual(len(dataset), 20)
                self.assertGreater(changed[0], baseline[0])
                self.assertLessEqual(changed[1], baseline[1])
                self.assertEqual(changed[0], sum(topic.recorded for topic in dataset))

    def test_title_match_outweighs_same_terms_in_body(self) -> None:
        rows = _candidates(DEV[0])
        title = rows[-1]
        body = dict(title, locator_json='{"section":"Appendix"}')
        self.assertGreater(passage_rank(title, {"refund", "window"}, set(), True), passage_rank(body, {"refund", "window"}, set(), True))


class TitleOnlyGuideTest(GitKBCase):
    def test_code_source_with_titles_mode_does_not_count_as_a_guide(self) -> None:
        source = {"name": "app", "kind": "code", "location": str(self.user / "code"),
                  "main_branch": "main", "settings_json": json.dumps({"mode": "titles"})}
        self.ok("record", "source", "--json", json.dumps(source))
        for command in ("fetch", "ingest", "extract", "build"):
            self.ok(command)
        result = json.loads(self.ok("answer", "어떻게 영수증을 발행하나요", "--json", "--offline"))
        self.assertFalse(any(_NO_GUIDE in line for line in result["about"]), result["about"])

    def test_missing_heading_source_is_only_reported_as_unread(self) -> None:
        self.ok("add_source", "guide", str(self.user / "docs"), "--kind", "doc", "--titles-only")
        for command in ("fetch", "ingest", "extract", "build"):
            self.ok(command)
        self.user.rename(self.tmp / "moved")
        result = json.loads(self.ok("answer", "어떻게 영수증을 발행하나요", "--json", "--offline"))
        self.assertFalse(result["facts"])
        self.assertTrue(any(line.startswith("읽지 못한 원본: guide") for line in result["about"]), result["about"])
        self.assertIn(f"{_NO_GUIDE}. 확인한 원본: 없음", result["about"])

    def test_search_heading_without_body_and_check_after_rename(self) -> None:
        self.ok("add_source", "guide", str(self.user / "docs"), "--kind", "doc", "--titles-only")
        for command in ("fetch", "ingest", "extract", "build"):
            self.ok(command)
        heading = json.loads(self.ok("answer", "refund rule", "--json", "--offline"))
        self.assertIn(DOC_FIRST, heading["about"])
        self.assertTrue(heading["facts"])
        body = json.loads(self.ok("answer", "thirty days", "--json", "--offline"))
        self.assertFalse(any("thirty" in str(fact).casefold() for fact in body["facts"]))
        absent = json.loads(self.ok("answer", "어떻게 영수증을 발행하나요", "--json", "--offline"))
        self.assertTrue(any(_NO_GUIDE in line and "guide" in line for line in absent["about"]))
        commit_push(self.author, {"docs/guide.md": "# Return Policy\n\nThe refund window is thirty days.\n"}, "rename heading")
        self.ok("fetch")
        checked = self.cli("check")
        self.assertIn("heading changed or removed", checked.stdout + checked.stderr)
