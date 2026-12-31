"""An AI of another session confirms a line of the work log; the one that wrote it does not, and nobody takes it for a person."""

from __future__ import annotations

import json
import os
import unittest
from unittest import mock

from gungye_wiki.adapters.ai_session import session_here
from gungye_wiki.application.review_uc import add_review_verdict, next_review_item, promote_row
from gungye_wiki.domain.row_hash import checked_by_person
from gungye_wiki.domain.who_wrote import sealed
from scripts import promote, review
from scripts._wiring import load_kb_context
from tests.test_log_write import DAY, WriteCase

WRITER, OTHER, THIRD = (f"{n * 8}-2222-3333-4444-555555555555" for n in "193")


class SessionCase(WriteCase):
    def as_session(self, number: str):  # noqa: ANN201
        return mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": number})

    def checked(self, line_id: str, session: str, verdict: str = "pass") -> str:
        """An independent review and the promotion after it; "" or why not. By the commands: `test_by_the_commands`."""
        key = f"node:log.{DAY}.{line_id}"
        ctx = load_kb_context(str(self.kb), sources="skip")
        with ctx.codec.look(str(ctx.dump_dir)) as unit:
            item = next_review_item(unit.everything(), {key})
        assert item is not None
        with self.as_session(session):
            here = sealed(ctx.cfg.identity.id, session_here())
        kb = (str(ctx.dump_dir), ctx.pack, ctx.check_rows)
        done = add_review_verdict(ctx.codec, ctx.clock, *kb, row_key=key, verdict=verdict, reason="looked", expected_sha256=item.row_sha256, session=here)
        if done.ok and verdict == "pass":
            done = promote_row(ctx.codec, *kb, key)
        return str(done.error or "")


class TestAnotherAIConfirms(SessionCase):
    def setUp(self) -> None:
        super().setUp()
        with self.as_session(WRITER):
            self.add("done", "[shop] 고침 ^a1")
            self.run_as(0, "index")

    def test_another_session_confirms_and_it_is_told_from_a_person(self) -> None:
        self.assertEqual(self.checked("a1", OTHER), "")
        self.assertIn("nothing to change", self.run_as(0, "index"))  # it stays so
        self.assertIn("`[confirmed:model]`", self.run_as(0, "report", "--day", DAY))

    def test_a_person_can_still_say_it_themselves(self) -> None:
        self.assertEqual(self.checked("a1", OTHER), "")
        self.assertIn("another AI", self.run_as(0, "confirm", "a1", typed="a1\n"))
        self.assertIn(f"node:log.{DAY}.a1", checked_by_person(self.rows()))

    def test_by_the_commands(self) -> None:
        key, at = f"node:log.{DAY}.a1", ("--kb", str(self.kb))
        for session, code in ((WRITER, 1), (OTHER, 0)):
            with self.as_session(session):
                sha = json.loads(self.run_as(0, "next", "--row-key", key, *at, command=review))["row_sha256"]
                self.run_as(code, "add", "--row-key", key, "--sha256", sha, "--verdict", "pass", "--reason", "looked", *at, command=review)
        self.run_as(0, key, *at, command=promote)
        self.assertEqual(self.grades()["a1"], "confirmed")

    def test_the_session_that_wrote_it_does_not(self) -> None:
        self.assertIn("the AI session that wrote", self.checked("a1", WRITER))
        self.assertEqual((self.grades()["a1"], self.rows().table("review")), ("heuristic", []))

    def test_nor_one_that_does_not_say_who_it_is(self) -> None:
        self.assertIn("not known", self.checked("a1", ""))
        self.assertEqual(self.grades()["a1"], "heuristic")

    def test_nor_any_where_the_writer_is_unknown(self) -> None:
        self.add("done", "[shop] 누가 적었는지 모름 ^a2")  # no session said who it is
        self.run_as(0, "index")
        self.assertIn("not known", self.checked("a2", OTHER))
        self.assertEqual(set(self.grades().values()), {"heuristic"})

    def test_a_line_brings_no_session_of_its_own(self) -> None:
        with self.as_session(WRITER):
            self.assertIn("session", self.add("done", "[shop] 다른 이름을 댐 (session: 000000000000) ^a4", expected=1))
            self.add("done", "[shop] 회의 이름은 됨 (session: 월요일) ^a5")
            self.run_as(0, "index")
        self.assertIn("the AI session that wrote", self.checked("a5", WRITER))

    def test_a_changed_line_is_open_again(self) -> None:
        self.assertEqual(self.checked("a1", OTHER), "")
        self.day.write_text(self.day.read_text(encoding="utf-8").replace("고침", "안 고침"), encoding="utf-8")
        self.run_as(0, "index")
        self.assertEqual(self.grades()["a1"], "heuristic")


class TestWhatFollows(SessionCase):
    def test_who_ended_a_line_does_not_confirm_that(self) -> None:
        with self.as_session(WRITER):
            self.add("todo", "[shop] 다듬기 ^t1")
        with self.as_session(OTHER):
            self.add("done", "[shop] 다듬음 (ends: ^t1) ^a1")
            self.run_as(0, "index")
        self.assertIn("the AI session that wrote", self.checked("t1", OTHER))
        self.assertEqual(self.checked("t1", THIRD), "")

    def test_a_decision_of_a_person_holds_until_a_person_says_so(self) -> None:
        self.run_as(0, "init", typed="y\n")
        self.add("decision", "[shop] 7일 ^d1", typed="y\n")
        with self.as_session(WRITER):
            self.add("decision", "[shop] 9일 (replaces: ^d1) ^d2")
            self.run_as(0, "index")
        self.assertEqual(self.checked("d2", OTHER), "")
        self.run_as(0, "index")
        self.assertNotIn("replaces", {e["rel"] for e in self.rows().table("edge")})

    def test_a_better_lesson_stays_a_proposal(self) -> None:
        self.run_as(0, "init", typed="y\n")
        self.add("lesson", "[shop] 짧았다 -> 더한다 ^l1", typed="y\n")
        with self.as_session(WRITER):
            self.add("lesson", "[shop] 길었다 -> 뺀다 (corrects: ^l1) ^l2")
            self.run_as(0, "index")
        self.assertEqual(self.checked("l2", OTHER), "")
        said = self.run_as(0, "lessons", "--project", "shop")
        self.assertIn("고치자는 제안, [confirmed:model]: 뺀다", said)
        self.assertEqual(said.count("- "), 1, said)


del SessionCase, WriteCase

if __name__ == "__main__":
    unittest.main()
