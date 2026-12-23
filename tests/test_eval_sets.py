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
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.clock import FixedClock  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.application.review_uc import add_review_verdict  # noqa: E402
from kagkit.application.words_uc import add_words  # noqa: E402
from kagkit.application.eval_uc import count_blind_use, parse_set, search_version  # noqa: E402
from scripts import eval as eval_cli  # noqa: E402
from hosted import accept_places  # noqa: E402
from test_query_alignment import _shop_kb_copy  # noqa: E402

CHARGE = "fn.shop-code/payments.py::charge"
SHIP = "rule.cancel_before_ship"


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

    def test_an_old_index_says_so_and_a_refuted_word_does_not_count(self) -> None:
        path = self.write("a.json", [{"question": "쿵짝 타령", "expected": [CHARGE]}])
        folder, clock = str(self.kb / "dumps"), FixedClock(datetime(2026, 1, 2, tzinfo=timezone.utc))
        self.assertNotIn("run build.py", self.run_eval(path))
        self.assertTrue(add_words(SqlDumpCodec(), folder, PACK, {CHARGE: ["쿵짝 타령"]}).ok)
        shown = self.run_eval(path)
        self.assertIn("run build.py", shown)
        self.assertIn("ok eval a.json first=0/1 first5=0/1 first20=0/1 leads=1/1", shown)  # a lead is no answer
        self.assertIn("aligned=only a lead", shown)
        self.assertIn("if a review passed every unreviewed everyday word: first=1/1", shown)
        self.assertIn("without everyday words: first=0/1 first5=0/1 first20=0/1 leads=0/1", shown)
        self.assertTrue(add_review_verdict(
            SqlDumpCodec(), clock, folder, PACK, row_key=f"term:쿵짝 타령|say.{CHARGE}", verdict="refuted", reason="r").ok)
        shown = self.run_eval(path)
        self.assertEqual(shown.count("first=0/1 first5=0/1 first20=0/1 leads=0/1"), 4, shown)

    def test_a_set_below_its_floor_fails(self) -> None:
        questions = [{"question": "우주선 연료", "expected": [CHARGE]}]
        low = self.write("low.json", {"floor": {"first20": 1}, "questions": questions})
        fine = self.write("fine.json", {"floor": {"first20": 0}, "questions": questions})
        shown = self.run_eval(fine, low, code=1)
        self.assertIn("ok eval fine.json", shown)
        self.assertIn("low.json is below its floor: first20 0 < 1", shown)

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
        rows = SqlDumpCodec().read(str(self.kb / "dumps"))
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
