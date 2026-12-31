"""Question sets: ranks, right empty results, floors and blind sets."""

from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.application.review_uc import add_review_verdict  # noqa: E402
from gungye_wiki.application.words_uc import add_words  # noqa: E402
from gungye_wiki.application.eval_uc import count_blind_use, parse_set, search_version  # noqa: E402
from scripts import eval as eval_cli  # noqa: E402
from hosted import accept_places  # noqa: E402
from test_query_alignment import _shop_kb_copy  # noqa: E402

CHARGE = "fn.shop-code/payments.py::charge"
SHIP = "rule.cancel_before_ship"
REFUND = "decision.refund-days"
ASKED = "환불은 며칠까지 돼?"
TWO = [{"question": ASKED, "expected": [REFUND]}, {"question": "출고 전에 주문을 취소할 수 있어?", "expected": [SHIP]}]


PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))


class ParseSetTest(unittest.TestCase):
    def test_mistakes_are_named(self) -> None:
        good = {"question": "q", "expected": ["a"]}
        for data, said in (
            ([], "zero questions"), ({"questions": []}, "zero questions"), ("x", "a set is"), ({"q": 1}, "a set is"),
            ({"questions": [good], "flor": {}}, "unknown flor"), ({"questions": [good], "floor": {"top": 1}}, "floor takes"),
            ({"questions": [good], "floor": {"first": 0.5}}, "floor takes"), ({"questions": [good], "blind": "yes"}, "blind is"),
            (["q"], "question 1"), ([{"question": "q"}], "question 1"), ([{"question": " ", "expected": []}], "question 1"),
            ([good, {**good, "expected_citations": ["b"]}], "question 2"), ([{"question": "q", "expected": "a"}], "list of texts"),
            ([{"question": "q", "expected_citations": []}], r"'expected': \[\]"),
        ):
            with self.assertRaisesRegex(ValueError, said, msg=str(data)):
                parse_set("s", data)
        self.assertEqual(parse_set("s", [good]).questions, (good,))


class EvalSetsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.kb, self.store, _ = _shop_kb_copy(self)
        accept_places(self, self.kb, ROOT / "examples" / "shop" / "code", ROOT / "examples" / "shop" / "docs")

    def write(self, name: str, data: object) -> str:
        path = self.kb / name  # inside the temporary folder
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def run_eval(self, *paths: str, code: int = 0, more: tuple[str, ...] = ()) -> str:
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            got = eval_cli.main(["--kb", str(self.kb), *(a for p in paths for a in ("--eval", p)), *more])
        self.assertEqual(got, code, out.getvalue())
        return out.getvalue()

    def test_ranks_and_right_empty_results(self) -> None:
        shown = self.run_eval(self.write("a.json", [
            {"question": "charge", "expected": [CHARGE]},
            {"question": "charge", "expected": [SHIP]},
            {"question": "우주선 연료", "expected": []},
            {"question": "charge 함수", "expected": []},
            {"question": "charge", "expected_citations": ["payments.py"]},
        ]))
        self.assertIn("ok eval a.json first=1/2 first5=1/2 first20=1/2 leads=0/2 nothing=1/2 cited=1/1", shown)
        self.assertIn("aligned=rank 1 Q=charge", shown)
        self.assertIn("without word groups:", shown)

    def test_the_quick_search_is_scored_by_its_places_and_without_the_floor(self) -> None:
        shown = self.run_eval(self.write("a.json", {"floor": {"first": 2}, "questions": [
            {"question": "charge", "expected": [CHARGE]}, {"question": "우주선 연료", "expected": []}, {"question": "charge", "expected_citations": ["payments.py"]}]}), more=("--quick",))
        self.assertIn("ok eval a.json --quick first=1/1 first5=1/1 first20=1/1 leads=0/1 nothing=1/1 cited=1/1", shown)
        self.assertIn("aligned=rank 1 Q=charge", shown)
        self.assertIn("aligned=HIT, place 1 Q=charge", shown)

    def test_the_wide_search_needs_groups(self) -> None:
        self.assertIn("group", self.run_eval(self.write("a.json", [{"question": "charge", "expected": [CHARGE]}]), more=("--global",), code=1))

    def test_an_old_index_says_so_and_a_refuted_word_does_not_count(self) -> None:
        path = self.write("a.json", [{"question": "쿵짝 타령", "expected": [CHARGE]}])
        folder, clock = str(self.kb / "dumps"), FixedClock(datetime(2026, 1, 2, tzinfo=timezone.utc))
        self.assertNotIn("run build.py", self.run_eval(path))
        self.assertTrue(add_words(WikiCodec(), folder, PACK, faults_of, {CHARGE: ["쿵짝 타령"]}).ok)
        shown = self.run_eval(path)
        self.assertIn("run build.py", shown)
        self.assertIn("ok eval a.json first=0/1 first5=0/1 first20=0/1 leads=1/1", shown)  # a lead is no answer
        self.assertIn("aligned=only a lead", shown)
        self.assertIn("if a review passed every unreviewed everyday word: first=1/1", shown)
        self.assertIn("without everyday words: first=0/1 first5=0/1 first20=0/1 leads=0/1", shown)
        self.assertTrue(add_review_verdict(
            WikiCodec(), clock, folder, PACK, faults_of, row_key=f"term:쿵짝 타령|say.{CHARGE}", verdict="refuted", reason="r").ok)
        shown = self.run_eval(path)
        self.assertEqual(shown.count("first=0/1 first5=0/1 first20=0/1 leads=0/1"), 4, shown)

    def test_a_set_below_its_floor_fails(self) -> None:
        questions = [{"question": "우주선 연료", "expected": [CHARGE]}]
        low = self.write("low.json", {"floor": {"first20": 1}, "questions": questions})
        fine = self.write("fine.json", {"floor": {"first20": 0}, "questions": questions})
        shown = self.run_eval(fine, low, code=1)
        self.assertIn("ok eval fine.json", shown)
        self.assertIn("low.json is below its floor: first20 0 < 1", shown)

    def decide(self, *rows_of: tuple[str, str, str]) -> None:
        """Write decisions, each (id, title, summary), into the dumps of the copy."""
        codec, folder = WikiCodec(), str(self.kb / "dumps")
        rows = codec.read(folder)
        for node, label, summary in rows_of:
            rows.upsert("node", {"id": node, "type": "decision", "label": label, "summary": summary,
                                 "attrs_json": json.dumps({"state": "valid"}), "origin": "agent", "confidence": "heuristic"})
        codec.write(folder, rows)

    def failed(self, *paths: str, more: tuple[str, ...] = ()) -> list[str]:
        """What a failing run writes to stderr about its questions."""
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            got = eval_cli.main(["--kb", str(self.kb), *(a for p in paths for a in ("--eval", p)), *more])
        self.assertEqual(got, 1, err.getvalue())
        return [line for line in err.getvalue().splitlines() if line.startswith("FAIL") and "below its floor" not in line]

    def test_a_question_that_lost_its_place_is_named(self) -> None:
        self.decide((REFUND, "환불 기간", "며칠 안에 받는지 정한 것"))
        path = self.write("a.json", {"floor": {"first": 2}, "questions": TWO})
        self.assertIn("ok eval a.json first=2/2", self.run_eval(path))
        self.decide(*((f"decision.refund-extra-{n}", f"환불 {word}", f"며칠 걸리는지 {word}")
                      for n, word in enumerate(("수단", "수수료", "영수증", "알림", "담당", "사유"))))
        self.assertEqual(self.failed(path), [f'FAIL eval a.json: "{ASKED}" expected {REFUND}, now place 5 (needed 1)'])
        # the place asked for is the nearest one among the floors that the question misses
        both = self.write("b.json", {"floor": {"first": 2, "first5": 2, "first20": 2}, "questions": TWO})
        self.assertEqual(self.failed(both), [f'FAIL eval b.json: "{ASKED}" expected {REFUND}, now place 5 (needed 1)'])

    def test_what_was_not_found_at_all_is_named_for_every_floor(self) -> None:
        path = self.write("a.json", {"floor": {"first20": 1, "nothing": 1, "cited": 1}, "questions": [
            {"question": "우주선\n연료", "expected": [CHARGE, SHIP]},
            {"question": "charge 함수", "expected": []},
            {"question": "charge", "expected_citations": ["payments.py", "rocket.py"]},
        ]})
        lost = self.failed(path)
        self.assertEqual(lost[0], f'FAIL eval a.json: "우주선 연료" expected {CHARGE} or {SHIP}, not among the first 20')
        self.assertRegex(lost[1], r'^FAIL eval a\.json: "charge 함수" expected nothing, now \d+ (weak|unrelated)$')
        self.assertEqual(lost[2:], ['FAIL eval a.json: "charge" expected payments.py, rocket.py, not cited'])

    def test_at_most_twenty_questions_are_named(self) -> None:
        questions = [{"question": f"우주선 연료 {n}", "expected": [CHARGE]} for n in range(23)]
        lost = self.failed(self.write("a.json", {"floor": {"first20": 1}, "questions": questions}))
        self.assertEqual(len(lost), 21)
        self.assertIn('"우주선 연료 19"', lost[19])
        self.assertEqual(lost[20], "FAIL eval a.json: 23 questions lost their place; the first 20 are above")

    def test_a_blind_set_that_fails_prints_no_question(self) -> None:
        questions = [{"question": "우주선 연료", "expected": [CHARGE]}]
        path = self.write("b.json", {"blind": True, "floor": {"first20": 1}, "questions": questions})
        shown = self.run_eval(path, code=1)
        self.assertNotIn("우주선", shown)
        self.assertNotIn(CHARGE, shown)
        self.assertEqual(self.failed(path), ["FAIL eval b.json: 1 question lost its place; --show prints it"])
        self.assertEqual(self.failed(path, more=("--show",)), [f'FAIL eval b.json: "우주선 연료" expected {CHARGE}, not among the first 20'])

    def test_a_kb_without_a_question_file_says_so(self) -> None:
        shown = self.run_eval(code=1)
        self.assertTrue(shown.endswith(f"FAIL eval file not found: {self.kb.resolve().parent / 'eval.json'}\n"), shown)
        self.assertNotIn("lost", shown)

    def test_a_row_that_is_gone_makes_the_set_out_of_date(self) -> None:
        path = self.write("old.json", [{"question": "charge", "expected": ["fn.none"]}])
        self.assertIn("no row fn.none", self.run_eval(path, code=1))

    def test_blind_questions_are_not_printed_and_wear_out(self) -> None:
        path = self.write("b.json", {"blind": True, "questions": [{"question": "charge", "expected": [CHARGE]}]})
        shown = self.run_eval(path)
        self.assertNotIn("Q=charge", shown)
        self.assertNotIn("WARN", shown)
        with mock.patch.object(eval_cli, "WORN_OUT", 1):
            shown = self.run_eval(path, more=("--show",))
        self.assertIn("Q=charge", shown)
        self.assertIn("WARN eval b.json has met 1 versions", shown)

    def test_a_changed_word_and_a_changed_program_count(self) -> None:
        fs, kb = LocalFS(ROOT), str(self.kb)
        tested = parse_set("b", {"blind": True, "questions": [{"question": "q", "expected": []}]})
        rows = WikiCodec().read(str(self.kb / "dumps"))
        first = search_version(rows, "program")
        self.assertEqual([count_blind_use(fs, kb, tested, first) for _ in range(5)], [1] * 5)
        rows.upsert("term", {"term": "새말", "concept": rows.table("concept")[0]["key"], "origin": "agent", "evidence": "", "confidence": "heuristic"})
        second = search_version(rows, "program")
        self.assertEqual([count_blind_use(fs, kb, tested, v) for v in (second, first, "third")], [2, 2, 3])
        self.assertNotEqual(second, search_version(rows, "another weight"))
        other = parse_set("b", [{"question": "new", "expected": []}])
        self.assertEqual(count_blind_use(fs, kb, other, first), 1)


if __name__ == "__main__":
    unittest.main()
