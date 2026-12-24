"""A passage of a document that answers a question is shown whether or not rows were found."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from old_form import commit  # noqa: E402
from kagkit.adapters.vcs.git_facts import command_scope  # noqa: E402
from kagkit.adapters.vcs.trust import outside_fact, remember  # noqa: E402
from kagkit.domain.alignment import asks_for_code  # noqa: E402
from kagkit.domain.passages import BESIDE, beside_rows  # noqa: E402
from scripts import answer, build, extract, fetch, ingest, init, query, record  # noqa: E402

WINDOW = "환불은 결제 후 7일 이내에만 요청할 수 있다."
QUESTIONS = {
    "환불 가능 기간은 어디서 검사해?": WINDOW,
    "환불은 며칠 안에 요청할 수 있어?": WINDOW,
    "쿠폰을 쓴 주문은 얼마를 환불해?": "쿠폰을 사용한 주문은 쿠폰 할인 금액을 제외한 금액만",
}


SET = json.loads((ROOT / "tests/fixtures/docs_beside_code/questions.json").read_text(encoding="utf-8"))
# What was reached: questions with an answer in (a document, the code); then unmarked wrong rows for these and for questions without an answer.
# Of the 48 one is the file that holds `check_refund_window`: linked to the row that is asked for by name, so not called weak.
REACHED = {"shop": {"first": (10, 5), "shown": (10, 13), "wrong": (31, 38, 2)}, "library": {"first": (8, 8), "shown": (8, 9), "wrong": (15, 28, 0)}}


class _DocsAndCode(unittest.TestCase):
    SOURCES: tuple[tuple[str, str, str], ...]

    @classmethod
    def setUpClass(cls) -> None:
        cls.top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, KAG_CACHE_DIR=str(cls.top / "cache"), KAG_CONFIG_DIR=str(cls.top / "settings")))
        cls.kb = cls.top / "kb"
        cls.cli(init, "--pack", "packs/code-repo")
        for name, kind, place in cls.SOURCES:
            folder = cls.top / name
            shutil.copytree(ROOT / place, folder, ignore=shutil.ignore_patterns("__pycache__"))
            commit(folder, {})
            remember(folder, outside_fact(cls.kb))
            cls.cli(record, "source", "--json", json.dumps({"name": name, "kind": kind, "location": str(folder), "main_branch": None, "settings_json": "{}"}))
        for step in (fetch, ingest, extract, build):
            cls.cli(step)

    @classmethod
    def cli(cls, command: ModuleType, *args: str) -> str:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = command.main([*args, "--kb", str(cls.kb)])
        assert code == 0, (command.__name__, out.getvalue(), err.getvalue())
        return out.getvalue()

    def facts(self, question: str, *more: str) -> list[dict[str, Any]]:
        return json.loads(self.cli(answer, question, "--format", "json", *more))["facts"]

    def the_set_stays(self, name: str) -> None:
        """No question is written to fit the order of the answers."""
        case = next(case for case in SET if case["name"] == name)
        first, shown, wrong = ({"doc": 0, "code": 0, "none": 0} for _ in range(3))
        with command_scope():  # the sources do not change between two questions
            answers = [self.facts(item["q"]) for item in case["questions"]]
        for item, facts in zip(case["questions"], answers, strict=True):
            right = [
                any(w in e["excerpt"] for e in f["evidence"] for w in item["right"]) if f["type"] == "chunk" else any(f["id"].endswith(f"::{w}") for w in item["right"])
                for f in facts
            ]
            first[item["in"]] += right[:1] == [True]
            shown[item["in"]] += any(right)
            wrong[item["in"]] += sum(not f["weak"] and not fine for f, fine in zip(facts, right, strict=True))
        reached = REACHED[name]
        for at, kind in enumerate(("doc", "code")):
            self.assertGreaterEqual(first[kind], reached["first"][at], kind)
            self.assertGreaterEqual(shown[kind], reached["shown"][at], kind)
        for at, kind in enumerate(("doc", "code", "none")):
            self.assertLessEqual(wrong[kind], reached["wrong"][at], kind)


class DocsBesideCodeTest(_DocsAndCode):
    SOURCES = (("docs", "doc", "examples/shop/docs"), ("code", "code", "examples/shop/code"))

    def test_the_questions_about_the_shop(self) -> None:
        self.the_set_stays("shop")

    def test_a_passage_stands_before_functions_that_hold_no_word_more(self) -> None:
        facts = self.facts("쿠폰을 쓴 주문은 얼마를 환불해?")
        self.assertEqual(facts[0]["type"], "chunk")
        self.assertIn("쿠폰을 사용한 주문은", facts[0]["evidence"][0]["excerpt"])
        self.assertTrue([f for f in facts if f["type"] == "function" and not f["weak"]])

    def test_who_asks_for_code_gets_it_first(self) -> None:
        facts = self.facts("쿠폰을 주문에 적용하는 함수 이름이 뭐야?")
        self.assertTrue(facts[0]["id"].endswith("::apply_coupon"), facts[0]["id"])
        self.assertIn("chunk", {f["type"] for f in facts if not f["weak"]})

    def test_a_function_asked_for_by_name_is_no_weak_row_and_brings_only_what_is_linked_to_it(self) -> None:
        firm = [f["id"].split("/")[-1] for f in self.facts("check_refund_window 는 뭘 부르지?") if not f["weak"]]
        self.assertEqual(firm, ["refunds.py::check_refund_window", "refunds.py"])

    def test_the_sentence_is_shown_by_both_commands_although_functions_were_found(self) -> None:
        for question, sentence in QUESTIONS.items():
            with self.subTest(question):
                facts = self.facts(question)
                self.assertTrue([f for f in facts if f["type"] != "chunk"])
                right = [f for f in facts if f["type"] == "chunk" and sentence in f["evidence"][0]["excerpt"]]
                self.assertEqual([(f["weak"], f["confidence"]) for f in right], [(False, "heuristic")])
                self.assertTrue(right[0]["evidence"][0]["locator"].startswith("refund-policy.md"))
                self.assertIn(sentence, self.cli(answer, question))
                self.assertIn(sentence, self.cli(query, question))

    def test_no_weak_row_comes_before_it_and_no_more_than_a_few_are_shown(self) -> None:
        for question in QUESTIONS:
            facts = self.facts(question)
            passages = [i for i, f in enumerate(facts) if f["type"] == "chunk"]
            self.assertLessEqual(len(passages), BESIDE)
            self.assertFalse([f["id"] for f in facts[: max(passages)] if f["weak"]])

    def test_the_output_says_which_is_which(self) -> None:
        question = next(iter(QUESTIONS))
        self.assertIn("검토한 사실이 아닙니다", self.cli(answer, question))
        self.assertIn("text of the sources and no reviewed rows", self.cli(query, question))
        self.assertNotIn("검토한 사실이 아닙니다", self.cli(answer, "check_loan"))

    def test_a_passage_that_holds_too_little_stays_out(self) -> None:
        for question in ("which function charges a payment?", "주문 내역을 엑셀로 내려받을 수 있어?"):
            facts = self.facts(question)
            self.assertTrue(facts)
            self.assertFalse([f["id"] for f in facts if f["type"] == "chunk"], question)

    def test_who_asks_for_rows_of_a_kind_gets_only_these(self) -> None:
        facts = self.facts("환불 가능 기간은 어디서 검사해?", "--type", "function")
        self.assertEqual([f["id"] for f in facts if f["type"] == "chunk"], [])


class DocsBesideInventedCodeTest(_DocsAndCode):
    SOURCES = (("docs", "doc", "examples/town-library/regulations"), ("code", "code", "tests/fixtures/docs_beside_code/library"))

    def test_the_questions_about_the_library(self) -> None:
        self.the_set_stays("library")


class AsksForCodeTest(unittest.TestCase):
    def test_words_of_code_and_names_that_only_code_has(self) -> None:
        for question in ("환불하는 함수는?", "어느 파일에 있어?", "check_refund_window 는 뭘 부르지?", "refundWindow", "which Function charges?"):
            self.assertTrue(asks_for_code(question), question)
        for question in ("환불 가능 기간은 어디서 검사해?", "쿠폰을 쓴 주문은 얼마를 환불해?", "2026_1 분기", "where are refunds explained?"):
            self.assertFalse(asks_for_code(question), question)


class RecordedRowTest(unittest.TestCase):
    def test_a_recorded_rule_stays_before_the_passage(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, KAG_CACHE_DIR=folder):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(answer.main(["환불 언제까지 돼요?", "--kb", str(ROOT / "examples" / "shop" / "kb"), "--format", "json"]), 0)
        facts = json.loads(out.getvalue())["facts"]
        at = [f["type"] for f in facts].index("chunk")
        self.assertEqual((facts[0]["id"], facts[0]["confidence"]), ("rule.refund_window", "confirmed"))
        self.assertGreater(at, 0)

    def test_the_passage_behind_a_shown_row_is_not_shown_twice(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, KAG_CACHE_DIR=folder):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(answer.main(["환불 가능 기간", "--kb", str(ROOT / "examples" / "shop" / "kb"), "--format", "json"]), 0)
        facts = json.loads(out.getvalue())["facts"]
        texts = [e["excerpt"] for f in facts for e in f["evidence"] if WINDOW in e["excerpt"]]
        self.assertEqual(len(texts), 1)
        self.assertNotEqual(facts[0]["type"], "chunk")


class BesideRowsTest(unittest.TestCase):
    def test_strong_ones_only_and_not_the_evidence_of_a_row(self) -> None:
        hits = [{"chunk_id": f"c{i}", "source": "docs", "locator_json": f"p{i}"} for i in range(6)]
        self.assertEqual([c["chunk_id"] for c in beside_rows(hits, {"c0", "c2", "c3", "c4", "c5"}, {("docs", "p0")})], ["c2", "c3", "c4"])
        self.assertEqual(beside_rows(hits, set(), set()), [])
        every = {hit["chunk_id"] for hit in hits}
        self.assertEqual([len(beside_rows(hits, every, set(), limit)) for limit in (4, 10, 12, 20)], [3, 3, 5, 6])  # as the answer promises


if __name__ == "__main__":
    unittest.main()
