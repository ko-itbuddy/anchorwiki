"""A model's review confirms no row without evidence; a person can, and then the answer says so."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.domain.answer_schema import validate_ai_response_against_packet  # noqa: E402
from kagkit.domain.model import MODEL, PERSON, normalize_row  # noqa: E402
from kagkit.domain.row_hash import compute_row_sha256, confirmed_without_evidence, parse_row_key  # noqa: E402
from scripts import answer, check, promote, query, record, review, words  # noqa: E402
from tests import test_refuted  # noqa: E402
from tests.test_confirmed_by import Typed  # noqa: E402
from tests.test_map_kb import run  # noqa: E402
from tests.hashes import read_of  # noqa: E402

GIFT, WRAP = "rule.gift_wrapping", "fn.shop-code/orders.py::create_order"
NODE, EDGE = f"node:{GIFT}", f"edge:{WRAP}|implements|{GIFT}"
REFUSED = "has no evidence, so a model's review cannot confirm it"


class TestConfirmNeedsEvidence(unittest.TestCase):
    setUpClass = classmethod(test_refuted.TestRefutedRows.setUpClass.__func__)
    ok = test_refuted.TestRefutedRows.ok
    plan = test_refuted.TestRefutedRows.plan

    def setUp(self) -> None:
        test_refuted.TestRefutedRows.setUp(self)
        rule = {"id": GIFT, "type": "policy_rule", "label": "gift wrapping", "summary": "gift wrapping costs 3000 won",
                "attrs_json": json.dumps({"doc_id": "gifts.md", "section": "Gifts"}), "origin": "agent", "confidence": "heuristic"}
        rows = self.rows()  # stored earlier, without evidence: the gateway refuses such a row now
        rows.upsert("node", normalize_row("node", rule))
        rows.upsert("edge", {"src": WRAP, "rel": "implements", "dst": GIFT, "origin": "agent", "confidence": "heuristic"})
        self.assertFalse(SqlDumpCodec().write(str(self.kb / "dumps"), rows))

    def rows(self):
        return test_refuted.stored(self.kb)

    def grade(self, key: str) -> str:
        table, pk = parse_row_key(key)
        return self.rows().get(table, pk)["confidence"]

    def verdict(self, key: str, by_person: bool = False, verdict: str = "pass") -> tuple[int, str, str]:
        with mock.patch.object(sys, "stdin", Typed(f"{key}\n" if by_person else "")):
            return run(review.main, "add", "--kb", str(self.kb), "--row-key", key, *read_of(self.kb, key), "--verdict", verdict, "--reason", "read it",
                       *(["--by-person"] if by_person else []))

    def as_before(self, key: str, by: str = "1") -> None:
        """Confirmed the way it was possible before: a pass on the row as it is, and the grade."""
        rows = self.rows()
        table, pk = parse_row_key(key)
        row = rows.get(table, pk)
        rows.upsert("review", {
            "row_key": key, "round": 1, "verdict": "pass", "row_sha256": compute_row_sha256(table, row, []), "reason": "read it",
            "reviewer_checklist_version": by, "reviewed_at": "2026-12-01T00:00:00+00:00"})
        rows.upsert(table, dict(row, confidence="confirmed"))
        SqlDumpCodec().write(str(self.kb / "dumps"), rows)

    def graph(self) -> str:
        return self.plan(("Seed", {"text": "gift wrapping", "limit": 1}, "s"), ("Expand", {"var": "s"}, "g"))

    def packet(self, *asked: str) -> dict:
        return json.loads(self.ok(answer, *asked, "--format", "json"))

    def fact(self, *asked: str) -> dict:
        return next(f for f in self.packet(*asked)["facts"] if f["id"] == GIFT)

    def edge(self) -> dict:
        return next(e for e in self.packet("--plan", self.graph())["edges"] if (e["src"], e["dst"]) == (WRAP, GIFT))

    def lines(self, script, name: str, *asked: str) -> list[str]:
        found = [x for x in self.ok(script, *asked).splitlines() if name in x and not x.startswith(("#", "Q:"))]
        self.assertTrue(found)
        return found

    def test_a_models_pass_is_refused_and_leaves_no_review(self) -> None:
        for key in (NODE, EDGE):
            with self.subTest(key):
                code, _, err = self.verdict(key)
                self.assertEqual((code, REFUSED in err), (1, True), err)
                self.assertNotIn(key, [r["row_key"] for r in self.rows().table("review")])
                self.assertEqual(self.verdict(key, verdict="unresolved")[0], 0)  # any other verdict is possible
                self.assertEqual(self.grade(key), "heuristic")

    def test_a_pass_that_was_stored_before_does_not_confirm(self) -> None:
        for key in (NODE, EDGE):
            with self.subTest(key):
                self.as_before(key)
                rows = self.rows()
                table, pk = parse_row_key(key)
                rows.upsert(table, dict(rows.get(table, pk), confidence="heuristic"))
                SqlDumpCodec().write(str(self.kb / "dumps"), rows)
                code, _, err = run(promote.main, key, "--kb", str(self.kb))
                self.assertEqual((code, REFUSED in err), (1, True), err)
                self.assertEqual(self.grade(key), "heuristic")

    def test_with_evidence_a_model_confirms_as_before(self) -> None:
        cited = next(e for e in self.rows().table("evidence") if e["row_key"] == "node:rule.refund_window")
        proof = {k: cited[k] for k in ("kind", "source", "locator_json", "anchor_json")}
        rule = dict(self.rows().get("node", (GIFT,)))
        self.ok(record, "node", "--json", json.dumps(rule), "--evidence", json.dumps(proof))
        self.assertEqual(self.verdict(NODE)[0], 0)
        self.ok(promote, NODE)
        self.assertEqual(self.grade(NODE), "confirmed")
        self.assertNotIn("no_source", self.fact("gift wrapping"))

    def test_a_person_confirms_and_the_answer_says_that_no_source_is_given(self) -> None:
        for key in (NODE, EDGE):
            self.assertEqual(self.verdict(key, by_person=True)[0], 0)
            self.ok(promote, key)
            self.assertEqual(self.grade(key), "confirmed")
        for item in (self.fact("gift wrapping"), self.edge()):
            self.assertEqual((item["confidence"], item["confirmed_by"], item["no_source"]), ("confirmed", PERSON, True))
        for name, asked in ((f"`{GIFT}` (", ("gift wrapping",)), (f"--> `{GIFT}`", ("--plan", self.graph()))):
            for line in self.lines(answer, name, *asked):
                self.assertIn("[confirmed:person]", line)
                self.assertIn("근거 없음: 사람이 맞다고 했고, 출처는 적혀 있지 않음", line)
        for name, asked in ((f"{GIFT} (", ("gift wrapping",)), (f"--> {GIFT}", ("--plan", self.plan(
                ("Path", {"a": WRAP, "b": GIFT}, "p"))))):
            for line in self.lines(query, name, *asked):
                self.assertIn("[confirmed:person]", line)
                self.assertIn("[no source given: a person said so]", line)
        self.assertNotIn("최신 커밋/버전 해시와 연결되어 있습니다", self.ok(answer, "gift wrapping"))

    def test_a_reply_must_say_that_no_source_is_given(self) -> None:
        self.verdict(NODE, by_person=True)
        self.ok(promote, NODE)
        packet, text = self.packet("gift wrapping"), self.ok(answer, "gift wrapping")
        self.assertEqual(validate_ai_response_against_packet(text, packet), (True, []))
        good, errors = validate_ai_response_against_packet(text.replace("근거 없음", "").replace("출처는 적혀 있지 않음", ""), packet)
        self.assertFalse(good)
        self.assertIn("say that no source is given", " ".join(errors))

    def test_a_reply_about_only_such_a_row_needs_no_version(self) -> None:
        fact = {"id": GIFT, "confidence": "confirmed", "confirmed_by": PERSON, "no_source": True, "evidence": []}
        reply = f"| `[confirmed:person]` | `{GIFT}` | 근거 없음 (사람이 확인) | 3000원 |"
        self.assertEqual(validate_ai_response_against_packet(reply, {"facts": [fact]}), (True, []))
        sourced = {"id": "rule.x", "confidence": "confirmed", "confirmed_by": MODEL, "evidence": [{"version": "git:abcdef1"}]}
        self.assertFalse(validate_ai_response_against_packet(reply, {"facts": [fact, sourced]})[0])
        self.assertFalse(validate_ai_response_against_packet(reply.replace("person", "model"), {"facts": [{**fact, "confirmed_by": MODEL}]})[0])

    def test_check_names_what_a_model_confirmed_so_and_changes_nothing(self) -> None:
        def c9() -> str:
            return next(x for x in run(check.main, "--kb", str(self.kb))[1].splitlines() if "C9_" in x)

        self.assertTrue(c9().startswith("ok "), c9())
        self.as_before(NODE)
        self.as_before(EDGE, by=PERSON)
        before = {p.name: p.read_bytes() for p in (self.kb / "dumps").iterdir() if p.suffix != ".lock"}
        self.assertEqual(confirmed_without_evidence(self.rows()), {NODE: MODEL, EDGE: PERSON})
        said = c9()
        self.assertTrue(said.startswith("WARN "), said)
        self.assertIn(NODE, said)
        self.assertNotIn(EDGE, said)
        self.assertEqual({p.name: p.read_bytes() for p in (self.kb / "dumps").iterdir() if p.suffix != ".lock"}, before)
        self.assertEqual(self.verdict(NODE, by_person=True)[0], 0)  # a person takes it over
        self.assertTrue(c9().startswith("ok "), c9())

    def test_an_answer_does_not_show_what_a_model_confirmed_so_as_confirmed(self) -> None:
        self.as_before(NODE)
        self.as_before(EDGE)
        for item in (self.fact("gift wrapping"), self.edge()):
            self.assertEqual((item["confidence"], item["confirmed_by"], item["no_source"]), ("confirmed", MODEL, True))
        shown = self.lines(answer, f"`{GIFT}` (", "gift wrapping") + self.lines(answer, f"--> `{GIFT}`", "--plan", self.graph())
        for line in shown + self.lines(query, f"{GIFT} (", "gift wrapping"):
            self.assertNotIn("[confirmed", line)
            self.assertIn("미확인", line)
        for line in shown:
            self.assertIn("근거 없음: 모델의 검토만으로는 확인된 것이 아님", line)

    def test_words_rest_on_their_row_and_are_confirmed_as_before(self) -> None:
        self.ok(words, "--row", GIFT, "--add", "선물 포장지")
        waiting = json.loads(self.ok(words, "--review", "--row", GIFT))
        verdicts = [{"row_key": w["row_key"], "row_sha256": w["row_sha256"], "verdict": "pass", "reason": "fits"} for w in waiting["words"]]
        path = self.root / "verdicts.json"
        path.write_text(json.dumps(verdicts), encoding="utf-8")
        self.ok(words, "--judge", str(path))
        for word in verdicts:
            self.assertEqual(self.grade(word["row_key"]), "confirmed")
        self.assertEqual(confirmed_without_evidence(self.rows()), {})


if __name__ == "__main__":
    unittest.main()
