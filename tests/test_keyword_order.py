"""Who gives a word its keyword: the program where it is certain, then Jev when the user turned it on,
and the assistant gets what both leave open."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.application.keywords_uc import join_sure  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402
from kagkit.domain.row_hash import row_key_for_row  # noqa: E402
from tests.test_keyword_choice import LIMITS, PACK, _Held, _rows  # noqa: E402



def _made(rows: Rows, by: str) -> dict[str, str]:
    return {t["term"]: t["concept"] for t in rows.table("term") if t["evidence"].startswith(f"chosen by {by}:")}


class ProgramTest(unittest.TestCase):
    FILES = {"pay.py": ["open_chargeback", "readChargebacks"], "desk.py": ["CLOSE_CHARGEBACK"]}

    def _join(self, keywords: dict[str, list[str]]) -> _Held:
        held = _Held(_rows(self.FILES, keywords))
        self.joined = join_sure(held, "", PACK, limits=LIMITS)
        return held

    def test_the_same_word_in_another_form_is_joined_and_says_who_did_it(self) -> None:
        held = self._join({"refund": ["환불", "Charge-Backs"]})
        self.assertEqual((self.joined.joined, _made(held.rows, "program")), (1, {"chargeback": "refund"}))
        term = next(t for t in held.rows.table("term") if t["term"] == "chargeback")
        self.assertEqual((term["confidence"], term["evidence"]), ("heuristic", "chosen by program: 3 rows"))

    def test_a_second_run_writes_nothing(self) -> None:
        held = self._join({"refund": ["chargebacks"]})
        self.assertEqual((join_sure(held, "", PACK, limits=LIMITS).joined, held.writes), (0, 1))

    def test_a_word_that_leads_there_as_it_stands_needs_no_row(self) -> None:
        self.assertEqual(self._join({"refund": ["chargeback"]}).writes, 0)

    def test_a_shared_piece_or_two_keywords_are_not_certain(self) -> None:
        for keywords in ({"charge": ["charge", "back"]}, {"refund": ["chargebacks"], "dispute": ["charge backs"]}):
            with self.subTest(keywords):
                self.assertEqual(self._join(keywords).writes, 0)

    def test_what_a_review_refuted_is_not_made_again(self) -> None:
        rows = _rows(self.FILES, {"refund": ["chargebacks"]})
        rows.set_table("term", [*rows.table("term"), {
            "term": "chargeback", "concept": "refund", "origin": "agent", "evidence": "", "confidence": "heuristic"}])
        with mock.patch("kagkit.application.keywords_uc.refuted_rows", return_value={
                key for key in _keys(rows) if "chargeback" in key and "chargebacks" not in key}):
            held = _Held(rows)
            self.assertEqual((join_sure(held, "", PACK, limits=LIMITS).joined, held.writes), (0, 0))


def _keys(rows: Rows) -> list[str]:
    return [row_key_for_row("term", t) for t in rows.table("term")]


if __name__ == "__main__":
    unittest.main()
