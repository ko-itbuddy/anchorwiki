"""Everyday words of a row: a search finds the row by them, nothing shows them as facts."""

from __future__ import annotations

import io
import json
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.application.review_uc import count_review_items  # noqa: E402
from gungye_wiki.domain.alignment import expand  # noqa: E402
from gungye_wiki.domain.derived import compute_fingerprint  # noqa: E402
from scripts import answer, query, words  # noqa: E402
from hosted import accept_places  # noqa: E402
from test_query_alignment import _shop_kb_copy  # noqa: E402

CHARGE = "fn.shop-code/payments.py::charge"
CANCEL = "rule.cancel_before_ship"
PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))


def run(command, *args: str) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(out):
        code = command.main(list(args))
    return code, out.getvalue()


class RowWordsTest(unittest.TestCase):
    def setUp(self) -> None:
        kb, self.store, _ = _shop_kb_copy(self)
        accept_places(self, kb, ROOT / "examples" / "shop" / "code", ROOT / "examples" / "shop" / "docs")
        self.kb, self.dumps = str(kb), str(kb / "dumps")
        rows = self.rows()  # the example has words already: start without them
        for table, column in (("term", "concept"), ("node_concept", "concept"), ("concept", "key")):
            rows.set_table(table, [r for r in rows.table(table) if not r[column].startswith("say.")])
        rows.set_table("review", [r for r in rows.table("review") if "|say." not in r["row_key"]])
        WikiCodec().write(self.dumps, rows)
        self.file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "words.json"

    def rows(self):
        return WikiCodec().read(self.dumps)

    def words(self, *args: str, code: int = 0) -> str:
        done = run(words, "--kb", self.kb, *args)
        self.assertEqual(done[0], code, done[1])
        return done[1]

    def found(self, *terms: str) -> list[str]:
        self.store.rebuild(self.rows(), PACK, compute_fingerprint(PACK.raw_fingerprint, SqlDumpCodec().fingerprint(self.dumps)))
        self.assertEqual(self.store.search_nodes(list(terms)), [])  # what nobody reviewed is indexed apart
        return [n["id"] for n in self.store.search_said(list(terms))]

    def test_a_row_is_found_by_a_word_that_no_source_holds(self) -> None:
        self.assertEqual(self.found("대금"), [])
        self.assertIn("new=2", self.words("--row", CHARGE, "--add", "대금  받기; 카드 긁기;대금 받기"))
        self.assertEqual(self.found("대금"), [CHARGE])
        self.assertIn("new=0", self.words("--row", CHARGE, "--add", "대금 받기"))

    def test_the_words_stay_out_of_the_answer_and_out_of_other_rows(self) -> None:
        self.words("--row", CHARGE, "--add", "대금 받기;카드 긁기")
        rows = self.rows()
        found = expand("대금 받기", rows)
        self.assertEqual((found.nodes, found.added, found.said), ({}, [], {CHARGE: ["대금 받기"]}))
        self.assertEqual({t["confidence"] for t in rows.table("term") if t["concept"] == f"say.{CHARGE}"}, {"heuristic"})
        self.assertEqual(faults_of(rows, PACK), [])
        self.found("대금")
        code, shown = run(query, "대금", "--kb", self.kb)
        self.assertEqual(code, 0, shown)
        self.assertRegex(shown, rf"{re.escape(CHARGE)} .*\[found only through unreviewed everyday words: 대금 받기\]")
        self.assertNotIn("카드 긁기", shown)

    def test_a_file_of_words_and_what_is_missing(self) -> None:
        before = {r["id"] for r in json.loads(self.words("--missing"))}
        self.assertIn(CHARGE, before)
        self.assertFalse([i for i in before if i.startswith("idx.")])
        self.file.write_text(json.dumps({CHARGE: ["대금 받기"], CANCEL: ["안 살래요"]}, ensure_ascii=False), encoding="utf-8")
        self.words("--file", str(self.file))
        self.assertEqual(before - {r["id"] for r in json.loads(self.words("--missing"))}, {CHARGE, CANCEL})

    def test_a_mistake_writes_nothing(self) -> None:
        before = SqlDumpCodec().fingerprint(self.dumps)
        for given in ({"fn.none": ["x"]}, {CHARGE: ["x"], CANCEL: [" "]}, {}, [], {CHARGE: "x"}):
            self.file.write_text(json.dumps(given), encoding="utf-8")
            self.assertIn("FAIL", self.words("--file", str(self.file), code=1))
        self.words(code=2)
        self.words("--row", CHARGE, code=2)
        self.assertEqual(before, SqlDumpCodec().fingerprint(self.dumps))

    def packet(self, question: str) -> dict:
        out, err = io.StringIO(), io.StringIO()  # a first contact is told on stderr
        with redirect_stdout(out), redirect_stderr(err):
            code = answer.main([question, "--kb", self.kb, "--format", "json"])
        self.assertEqual(code, 0, err.getvalue())
        return json.loads(out.getvalue())

    def judge(self, verdict: str, *, code: int = 0, **change: str) -> str:
        item = json.loads(self.words("--review"))
        said = [dict(row_key=w["row_key"], row_sha256=w["row_sha256"], verdict=verdict, reason="read the row") for w in item["words"]]
        self.file.write_text(json.dumps([{**v, **change} for v in said], ensure_ascii=False), encoding="utf-8")
        return self.words("--judge", str(self.file), code=code)

    def test_a_row_that_only_an_unreviewed_word_leads_to_says_so_everywhere(self) -> None:
        window = "rule.refund_window"
        self.words("--row", window, "--add", "주차장 정산")
        packet = self.packet("주차장 정산은 어떻게 해?")
        self.assertEqual((packet["result"], packet["facts"]), ("nothing", []))
        self.assertEqual([(f["id"], f["found_by"]) for f in packet["leads"]], [(window, ["주차장 정산"])])
        code, shown = run(query, "주차장 정산은 어떻게 해?", "--kb", self.kb)
        self.assertIn("RESULT nothing", shown)
        self.assertRegex(shown, rf"\[leads\] 1 of 1 row.*\n.*{re.escape(window)} .*\[found only through unreviewed everyday words: 주차장 정산\]")
        table = run(answer, "주차장 정산은 어떻게 해?", "--kb", self.kb)[1]
        self.assertRegex(table.split("## 6. ")[1], rf"`{re.escape(window)}`.*\*\*\[검토 안 된 일상어로만 찾음")

    def test_it_stands_behind_a_row_that_fits_by_itself(self) -> None:
        label = next(n["label"] for n in self.rows().table("node") if n["id"] == CANCEL)
        self.words("--row", CHARGE, "--add", label, "--reason", "a test")
        packet = self.packet(label)
        self.assertEqual(packet["facts"][0]["id"], CANCEL)
        self.assertIn(CHARGE, [f["id"] for f in packet["leads"]])

    def test_an_everyday_phrase_takes_no_word_from_a_term(self) -> None:
        before = expand("환불 기간 알려줘", self.rows())
        self.words("--row", CANCEL, "--add", "환불 기간")
        after = expand("환불 기간 알려줘", self.rows())
        self.assertEqual((after.named, after.nodes, after.added), (before.named, before.nodes, before.added))
        self.assertEqual(after.said, {CANCEL: ["환불 기간"]})
        self.assertNotEqual(self.packet("환불 기간 알려줘")["facts"][0]["id"], CANCEL)

    def test_the_words_are_not_offered_as_known_ones(self) -> None:
        self.words("--row", CHARGE, "--add", "회식비 정산")
        self.assertEqual(self.packet("회식장 예약")["near"], [])

    def test_a_reviewed_word_counts_and_a_refuted_one_does_not(self) -> None:
        self.words("--row", CHARGE, "--add", "대금 받기")
        item = json.loads(self.words("--review", "--row", CHARGE))
        self.assertEqual((item["row"]["id"], [w["word"] for w in item["words"]]), (CHARGE, ["대금 받기"]))
        self.assertIn("FAIL", self.judge("pass", code=1, row_sha256="0" * 64))
        self.assertIn("FAIL", self.judge("fine", code=1))
        self.assertEqual(self.packet("대금 받기")["leads"][0]["found_by"], ["대금 받기"])  # nothing was written
        self.judge("pass")
        fact = self.packet("대금 받기")["facts"][0]
        self.assertEqual((fact["id"], fact["found_by"], fact["weak"]), (CHARGE, [], False))
        self.words("--row", CANCEL, "--add", "물리기 싫어")
        self.judge("refuted")
        packet = self.packet("물리기 싫어")
        self.assertEqual((packet["result"], packet["leads"]), ("nothing", []))
        self.assertIn("none", self.words("--review"))

    def test_the_words_do_not_stand_in_the_way_of_other_reviews(self) -> None:
        before = count_review_items(self.rows())
        self.words("--row", CHARGE, "--add", "대금 받기;카드 긁기")
        self.assertEqual(count_review_items(self.rows()), before)

    def test_a_word_of_another_row_or_a_term_needs_a_reason(self) -> None:
        self.words("--row", CHARGE, "--add", "대금 받기")
        for word in ("대금받기", "환불"):
            self.assertIn("already belongs to", self.words("--row", CANCEL, "--add", word, code=1))
        self.file.write_text(json.dumps({CHARGE: ["한 말"], CANCEL: ["한말"]}, ensure_ascii=False), encoding="utf-8")
        self.assertIn("already belongs to", self.words("--file", str(self.file), code=1))
        self.words("--row", CANCEL, "--add", "환불", "--reason", "people ask for both at once")
        item = json.loads(self.words("--review", "--row", CANCEL))
        self.assertEqual(item["words"][0]["reason"], "shared: people ask for both at once")


if __name__ == "__main__":
    unittest.main()
