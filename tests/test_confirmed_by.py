"""An answer says whether a model or a person confirmed a row."""

from __future__ import annotations

import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gungye_wiki.domain.answer_schema import validate_ai_response_against_packet  # noqa: E402
from gungye_wiki.domain.row_hash import checked_by_person  # noqa: E402
from scripts import answer, promote, query, review  # noqa: E402
from tests import test_refuted  # noqa: E402
from tests.test_map_kb import run  # noqa: E402
from tests.hashes import read_of  # noqa: E402

CANCEL, KEY = test_refuted.CANCEL, f"node:{test_refuted.CANCEL}"


class Typed(io.StringIO):
    def isatty(self) -> bool:
        return True


class TestWhoConfirmed(unittest.TestCase):
    setUpClass = classmethod(test_refuted.TestRefutedRows.setUpClass.__func__)
    setUp = test_refuted.TestRefutedRows.setUp
    ok = test_refuted.TestRefutedRows.ok
    around = test_refuted.TestRefutedRows.around

    def verdict(self, verdict: str, typed: str | None = None, reason: str = "read it") -> tuple[int, str, str]:
        more = [] if typed is None else ["--by-person"]
        with mock.patch.object(sys, "stdin", Typed(typed or "")):
            return run(review.main, "add", "--kb", str(self.kb), "--row-key", KEY, *read_of(self.kb, KEY), "--verdict", verdict, "--reason", reason, *more)

    def shown(self) -> set[str]:
        """Who confirmed the function, as the search, the answer and its data say."""
        found = {part for x in self.ok(query, "cancel_order").splitlines() if CANCEL in x and "function" in x
                 for part in ("model", "person", "tool-checked") if f"[confirmed:{part}]" in x or f"[{part}]" in x}
        text = self.ok(answer, "cancel_order")
        rows = [x for x in text.splitlines() if f"`{CANCEL}` (" in x]
        self.assertTrue(rows)
        found |= {part for part in ("model", "person", "tool-checked") if any(f"[confirmed:{part}]" in x or f"[{part}]" in x for x in rows)}
        packet = json.loads(self.ok(answer, "cancel_order", "--format", "json"))
        fact = next(f for f in packet["facts"] if f["id"] == CANCEL)
        self.assertEqual("confirmed_by" in fact, fact["confidence"] == "confirmed")
        return found | {fact.get("confirmed_by", fact["confidence"])}

    def test_a_model_and_a_person(self) -> None:
        self.assertEqual(self.shown(), {"heuristic"})
        self.assertEqual(self.verdict("pass")[0], 0)
        self.ok(promote, KEY)
        self.assertEqual(self.shown(), {"model"})
        self.assertIn("사람이 확인한 것은 아닙니다", self.ok(answer, "cancel_order"))
        self.assertEqual(self.verdict("pass", KEY + "\n")[0], 0)
        self.assertEqual(self.shown(), {"person"})
        self.assertEqual(self.verdict("pass")[0], 0)  # a model agrees: it is still the person's
        self.assertEqual(self.shown(), {"person"})

    def test_a_person_must_type_it(self) -> None:
        for typed in ("", "yes\n"):
            self.assertEqual(self.verdict("pass", typed)[0], 1)
        with mock.patch.object(sys, "stdin", io.StringIO(KEY + "\n")):  # no terminal: a program
            done = run(review.main, "add", "--kb", str(self.kb), "--row-key", KEY, "--verdict", "pass", "--reason", "x", "--by-person")
        self.assertEqual(done[0], 1)
        self.assertNotIn(KEY, [r["row_key"] for r in test_refuted.stored(self.kb).table("review")])

    def test_the_word_person_in_a_reason_proves_nothing(self) -> None:
        self.verdict("pass", reason="person: confirmed by the owner")
        self.ok(promote, KEY)
        self.assertEqual(self.shown(), {"model"})

    def test_a_person_can_decide_after_the_last_round(self) -> None:
        for _ in range(3):
            self.assertEqual(self.verdict("unresolved")[0], 0)
        self.assertEqual(self.verdict("pass")[0], 1)
        self.assertEqual(self.verdict("pass", KEY + "\n")[0], 0)
        self.ok(promote, KEY)
        self.assertEqual(self.shown(), {"person"})

    def test_a_later_verdict_or_other_content_ends_it(self) -> None:
        self.verdict("pass", KEY + "\n")
        rows = test_refuted.stored(self.kb)
        self.assertEqual(checked_by_person(rows), {KEY})
        node = rows.get("node", (CANCEL,))
        rows.upsert("node", dict(node, summary="something else"))
        self.assertEqual(checked_by_person(rows), frozenset())
        self.verdict("unresolved", KEY + "\n")
        self.verdict("pass")
        self.assertEqual(checked_by_person(test_refuted.stored(self.kb)), frozenset())

    def test_a_reply_may_not_turn_a_model_into_a_person(self) -> None:
        self.verdict("pass")
        self.ok(promote, KEY)
        text = self.ok(answer, "cancel_order")
        packet = json.loads(self.ok(answer, "cancel_order", "--format", "json"))
        self.assertEqual(validate_ai_response_against_packet(text, packet), (True, []))
        for written in ("[confirmed:person]", "[confirmed]"):
            ok, errors = validate_ai_response_against_packet(text.replace("[confirmed:model]", written), packet)
            self.assertFalse(ok)
            self.assertIn("write [confirmed:model]", errors[0])


if __name__ == "__main__":
    unittest.main()
