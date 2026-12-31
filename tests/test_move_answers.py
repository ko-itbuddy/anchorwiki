"""`migrate.py --format --answers`: every answer is checked against the line it answers before anything is exchanged."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.peers import PeersOfThisMachine  # noqa: E402
from gungye_wiki.domain.disclosure import KnownPeers, Peer  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT  # noqa: E402
from gungye_wiki.domain.row_hash import checked_by_person, latest_verdicts  # noqa: E402
from scripts import migrate  # noqa: E402
from test_move_format import content  # noqa: E402
from test_move_left import NEED_LOOK, _Left  # noqa: E402

KEY = "node:rule:refund-window"
ROW = {
    "id": "rule:refund-window", "type": "rule", "label": "refund window", "summary": "A refund is possible for 14 days.",
    "attrs_json": "{}", "origin": "owner", "confidence": "confirmed",
}


class _Answered(_Left):
    def break_the_rule(self) -> None:
        """Line 4 of the nodes lost a quote: no program can tell what was meant, a reader can."""
        lines = self.lines("node")
        self.assertIn(b"'rule', 'refund window'", lines[3])
        lines[3] = lines[3].replace(b"'rule', 'refund window'", b"rule, 'refund window'")
        self.put("node", *lines)

    def answer(self, answers: dict[str, Any]) -> tuple[int, str]:
        path = self.kb / ".state" / "move" / "answers.json"
        path.write_text(json.dumps(answers), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = migrate.main(["--format", "--without-text-of", "shop", "--answers", str(path), "--kb", str(self.kb)])
        return code, out.getvalue() + err.getvalue()

    def rows(self):  # noqa: ANN201
        return WikiCodec().read(str(self.kb / "dumps"))

    def node(self, key: str) -> dict[str, Any]:
        return self.rows().by_key("node")[(key,)]


class RowAnswerTest(_Answered):
    def test_a_row_with_the_values_of_the_line_is_taken_as_heuristic(self) -> None:
        self.break_the_rule()
        total = self.total()
        self.look()

        code, said = self.answer({"1": {"row": ROW}})

        self.assertEqual(code, 0, said)
        self.assertIn(f'codec = "{DEFAULT_FORMAT}"', self.settings())
        self.assertEqual(self.node("rule:refund-window"), {**ROW, "confidence": "heuristic"})
        self.assertIn(f"\nreview these again: {KEY}\n", said)
        self.assertEqual(said.splitlines()[-1], f"all {total} lines accounted for: {total - 1} moved, 0 repaired, 1 answered, 0 left out")

    def test_the_reviews_of_an_answered_row_do_not_count_any_more(self) -> None:
        self.break_the_rule()
        self.look()

        self.assertEqual(self.answer({"1": {"row": ROW}})[0], 0)

        rows = self.rows()
        said = sorted((r["round"], r["verdict"]) for r in rows.table("review") if r["row_key"] == KEY)
        self.assertEqual(said, [(1, "pass"), (2, "unresolved")])  # what was reviewed is kept
        self.assertEqual(latest_verdicts(rows)[KEY]["verdict"], "unresolved")
        self.assertNotIn(KEY, checked_by_person(rows))

    def test_a_value_that_stands_nowhere_is_refused_and_the_second_time_the_person_is_asked(self) -> None:
        self.break_the_rule()
        self.look()
        invented = {"1": {"row": {**ROW, "summary": "A refund is possible for 30 days."}}}

        code, said = self.answer(invented)

        self.assertEqual(code, NEED_LOOK, said)
        (entry,) = self.left()
        self.assertEqual(entry["refused"], "column summary: this value is not in the line, in its proposal or a default")
        self.assertNotIn("ask", entry)
        self.assertNotIn("30 days", said)
        self.assertIn('codec = "sqldump-3"', self.settings())

        code, said = self.answer(invented)

        self.assertEqual(code, NEED_LOOK, said)
        self.assertIn("ask", self.left()[0])
        self.assertIn("ask the person about dumps/node.sql line 4", said)

    def test_a_part_of_a_value_is_not_the_value(self) -> None:
        self.break_the_rule()
        self.look()

        code, said = self.answer({"1": {"row": {**ROW, "summary": "A refund"}}})

        self.assertEqual(code, NEED_LOOK, said)
        self.assertIn("column summary", self.left()[0]["refused"])

    def test_every_column_and_no_other(self) -> None:
        self.break_the_rule()
        self.look()
        for row in ({k: v for k, v in ROW.items() if k != "label"}, {**ROW, "note": "x"}, {**ROW, "label": 7}, "not a row"):
            with self.subTest(row=row):
                (self.kb / ".state" / "move" / "kept.json").unlink(missing_ok=True)
                self.look()

                code, said = self.answer({"1": {"row": row}})

                self.assertEqual(code, NEED_LOOK, said)
                self.assertTrue(self.left()[0]["refused"])

    def test_an_answer_that_is_none_of_the_kinds(self) -> None:
        self.break_the_rule()
        self.look()

        code, said = self.answer({"1": "do as you like", "7": {"row": ROW}})

        self.assertEqual(code, NEED_LOOK, said)
        self.assertIn("there is no line 7 on the list", said)
        self.assertTrue(self.left()[0]["refused"])


class SameAndAskTest(_Answered):
    def two_of_one_row(self) -> None:
        lines = self.lines("node")
        other = lines[3].replace(b"14 days", b"30 days")
        self.put("node", *lines, other)

    def test_the_line_that_holds_and_the_one_that_says_the_same_row(self) -> None:
        self.two_of_one_row()
        total = self.total()
        self.look()

        code, said = self.answer({"2": {"row": {**ROW, "summary": "A refund is possible for 30 days."}}, "1": {"same as": 2}})

        self.assertEqual(code, 0, said)
        self.assertEqual(self.node("rule:refund-window")["summary"], "A refund is possible for 30 days.")
        self.assertEqual(said.splitlines()[-1], f"all {total} lines accounted for: {total - 2} moved, 0 repaired, 2 answered, 0 left out")

    def test_a_row_that_stands_already_is_named_by_its_key(self) -> None:
        lines = self.lines("node")
        self.put("node", *lines, b"half a row of rule:refund-window\n")
        self.look()

        code, said = self.answer({"1": {"same as": KEY}})

        self.assertEqual(code, 0, said)
        self.assertEqual(self.node("rule:refund-window")["confidence"], "heuristic")
        self.assertIn(f"review these again: {KEY}", said)

    def test_same_as_what_is_not_there_is_refused(self) -> None:
        lines = self.lines("node")
        self.put("node", *lines, b"half a row\n")
        self.look()
        for target in ("node:rule:none", 1, 9, "edge:x|y|z"):
            with self.subTest(target=target):
                (self.kb / ".state" / "move" / "kept.json").unlink(missing_ok=True)
                self.look()

                self.assertEqual(self.answer({"1": {"same as": target}})[0], NEED_LOOK)

    def test_a_row_of_a_key_that_stands_is_refused(self) -> None:
        lines = self.lines("node")
        self.put("node", *lines, lines[3].replace(b"'rule', 'refund window'", b"rule, 'refund window'").replace(b"14 days", b"30 days"))
        self.look()

        code, said = self.answer({"1": {"row": {**ROW, "summary": "A refund is possible for 30 days."}}})

        self.assertEqual(code, NEED_LOOK, said)
        self.assertIn('answer "same as"', self.left()[0]["refused"])

    def test_a_question_for_the_person_is_shown_and_kept(self) -> None:
        self.break_the_rule()
        self.look()

        code, said = self.answer({"1": {"ask": "Is this still the rule?"}})

        self.assertEqual(code, NEED_LOOK, said)
        self.assertIn("ask the person about dumps/node.sql line 4: Is this still the rule?", said)
        self.assertEqual(self.left()[0]["ask"], "Is this still the rule?")
        self.look()
        self.assertEqual(self.left()[0]["ask"], "Is this still the rule?")

    def test_answers_are_kept_and_only_what_is_open_is_asked_again(self) -> None:
        self.break_the_rule()
        self.put("edge", *self.lines("edge"), b"half a row\n")
        self.look()
        self.assertEqual([entry["table"] for entry in self.left()], ["node", "edge"])

        self.assertEqual(self.answer({"1": {"row": ROW}})[0], NEED_LOOK)

        self.assertEqual([entry["number"] for entry in self.left()], [2])
        self.assertEqual(self.move()[0], NEED_LOOK)
        self.assertEqual([entry["number"] for entry in self.left()], [2])


class LeaveOutTest(_Answered):
    NOTE = "move-left-out.md"

    def half_a_row(self, text: str) -> None:
        self.put("node", *self.lines("node"), f"{text}\n".encode())

    def leave(self, *numbers: int) -> tuple[int, str]:
        """The question is asked, the person says to leave the lines out."""
        self.look()
        self.assertEqual(self.answer({str(n): {"ask": "What was this?"} for n in numbers})[0], NEED_LOOK)
        return self.answer({str(n): "leave it out" for n in numbers})

    def note(self) -> str:
        return (self.kb / self.NOTE).read_text(encoding="utf-8")

    def test_a_line_is_left_out_only_after_the_person_was_asked(self) -> None:
        self.half_a_row("half a row")
        self.look()

        code, said = self.answer({"1": "leave it out"})

        self.assertEqual(code, NEED_LOOK, said)
        self.assertIn("after the person was asked", self.left()[0]["refused"])
        self.assertFalse((self.kb / self.NOTE).exists())

    def test_the_line_stands_word_for_word_in_a_file_beside_the_rows_and_is_counted(self) -> None:
        self.half_a_row("half a row about the basket")
        total = self.total()

        code, said = self.leave(1)

        self.assertEqual(code, 0, said)
        self.assertIn("## node, line 6\n", self.note())
        self.assertIn("\n    half a row about the basket\n", self.note())
        self.assertIn("1 line is not a row of the wiki: it stands in move-left-out.md; commit that file", said)
        self.assertEqual(said.splitlines()[-1],
                         f"all {total} lines accounted for: {total - 1} moved, 0 repaired, 0 answered, 1 left out (move-left-out.md)")
        self.assertNotIn("about the basket", said)

    def test_the_words_of_a_line_that_may_not_be_committed_stay_in_the_backup(self) -> None:
        value = "hunter2" * 2
        for text, secret in (("half a row with pass" f"word={value}", value), ("half a row, call 010-0000-1234", "010-0000-1234")):
            with self.subTest(secret=secret):
                self.setUp()
                self.half_a_row(text)

                code, said = self.leave(1)

                self.assertEqual(code, 0, said)
                self.assertIn("## node, line 6\n", self.note())
                self.assertNotIn(secret, self.note() + said)
                self.assertNotIn("half a row", self.note())
                self.assertIn("in the backup alone", said)
                self.assertTrue(any(text.encode() in p.read_bytes() for p in (self.kb / ".state" / "backup").rglob("node.sql")))

    def test_a_line_that_names_another_wiki(self) -> None:
        self.half_a_row("half a row from Harbour")
        with mock.patch.object(PeersOfThisMachine, "known", new=KnownPeers((Peer("harbour", "h" * 13),))):
            code, said = self.leave(1)

        self.assertEqual(code, 0, said)
        self.assertNotIn("half a row", self.note())

    def test_a_file_of_the_user_is_not_written_over(self) -> None:
        self.half_a_row("half a row")
        (self.kb / self.NOTE).write_text("my own notes\n", encoding="utf-8")

        code, said = self.leave(1)

        self.assertEqual(code, 1, said)
        self.assertEqual(self.note(), "my own notes\n")
        self.assertIn("give it another name", said)
        self.assertIn('codec = "sqldump-3"', self.settings())

    def test_rows_that_still_name_what_was_left_out_are_said(self) -> None:
        lines = self.lines("node")
        lines[1] = lines[1].replace(b"'project', 'shop'", b"project, 'shop'")
        self.put("node", *lines)
        self.put("edge", b'INSERT INTO "edge" ("src", "rel", "dst", "origin", "confidence") VALUES '
                         b"('project:shop', 'has', 'rule:paused', 'owner', 'confirmed');\n")

        code, said = self.leave(1)

        self.assertEqual(code, 0, said)
        self.assertIn("edge.src missing node 'project:shop'", said)

    def test_a_review_that_is_left_out_leaves_its_row_to_be_reviewed_again(self) -> None:
        lines = self.lines("review")
        self.put("review", *lines, lines[0].replace(b"1, 'pass'", b"2, 'refuted"))

        code, said = self.leave(1)

        self.assertEqual(code, 0, said)
        self.assertIn(f"review these again: {KEY}", said)
        self.assertNotIn(KEY, checked_by_person(self.rows()))


class SaidByTheUserTest(_Answered):
    SAID = "said by the user"
    NEW = "A refund is possible for 30 days."

    def told(self, *columns: str, **values: str) -> dict[str, Any]:
        return {"row": {**ROW, "summary": self.NEW, **values}, self.SAID: list(columns)}

    def asked(self) -> None:
        self.break_the_rule()
        self.look()
        self.assertEqual(self.answer({"1": {"ask": "For how many days?"}})[0], NEED_LOOK)

    def test_after_the_ask_the_value_is_taken_and_counted(self) -> None:
        self.asked()

        code, said = self.answer({"1": self.told("summary")})

        self.assertEqual(code, 0, said)
        self.assertEqual(self.node("rule:refund-window"), {**ROW, "summary": self.NEW, "confidence": "heuristic"})
        self.assertEqual(latest_verdicts(self.rows())[KEY]["verdict"], "unresolved")
        self.assertIn(f"\nvalues that came from the user: 1; check these rows: {KEY}\n", said)

    def test_the_answer_holds_while_other_lines_are_open(self) -> None:
        self.put("edge", *self.lines("edge"), b"half a row\n")
        self.asked()
        self.assertEqual(self.answer({"1": self.told("summary")})[0], NEED_LOOK)
        self.assertEqual([entry["number"] for entry in self.left()], [2])
        self.assertEqual(self.answer({"2": {"ask": "What was this?"}})[0], NEED_LOOK)

        code, said = self.answer({"2": "leave it out"})

        self.assertEqual(code, 0, said)
        self.assertEqual(self.node("rule:refund-window")["summary"], self.NEW)
        self.assertIn(f"values that came from the user: 1; check these rows: {KEY}", said)

    def test_without_an_earlier_ask_it_is_refused(self) -> None:
        self.break_the_rule()
        self.look()

        code, said = self.answer({"1": self.told("summary")})

        self.assertEqual(code, NEED_LOOK, said)
        self.assertEqual(self.left()[0]["refused"], "a value of the user is taken only after the person was asked about the line")
        self.assertNotIn("30 days", said)

    def test_a_column_that_is_not_named_holds_as_before(self) -> None:
        self.asked()

        code, said = self.answer({"1": self.told("summary", label="money back")})

        self.assertEqual(code, NEED_LOOK, said)
        self.assertEqual(self.left()[0]["refused"], "column label: this value is not in the line, in its proposal or a default")

    def test_the_names_are_columns_of_the_row(self) -> None:
        self.asked()
        for names in ([], ["days"], "summary", [1]):
            with self.subTest(names=names):
                code, said = self.answer({"1": {**self.told(), self.SAID: names}})

                self.assertEqual(code, NEED_LOOK, said)
                self.assertIn(self.SAID, self.left()[0]["refused"])

    def test_a_key_personal_data_or_a_mask_is_not_taken_from_the_user(self) -> None:
        for value in ("pass" "word=" + "hunter2" * 2, "call 010-0000-1234", "[masked]"):
            with self.subTest(value=value):
                self.setUp()
                self.asked()

                code, said = self.answer({"1": self.told("summary", summary=value)})

                self.assertEqual(code, NEED_LOOK, said)
                self.assertTrue(self.left()[0]["refused"])
                self.assertNotIn(value, said)


class LoopTest(_Answered):
    def test_three_bad_lines_are_carried_to_the_end_and_none_is_lost(self) -> None:
        from collections import Counter

        before = self.files()
        before_without_rule = dict(before)
        rule = self.lines("node")[3]
        before_without_rule["node.sql"] = before["node.sql"].replace(rule, b"", 1)
        expected = content(before_without_rule)
        self.break_the_rule()
        self.put("node", *self.lines("node"), b"half a row of rule:refund-window\n")
        self.put("edge", *self.lines("edge"), b"half a row about the basket\n")
        total = self.total()
        self.look()
        self.assertEqual([entry["number"] for entry in self.left()], [1, 2, 3])

        code, said = self.answer({"1": {"row": ROW}, "2": {"same as": 1}, "3": {"ask": "What is this line?"}})

        self.assertEqual(code, NEED_LOOK, said)
        self.assertEqual([(entry["number"], entry["ask"]) for entry in self.left()], [(3, "What is this line?")])

        code, said = self.answer({"3": "leave it out"})

        self.assertEqual(code, 0, said)
        self.assertEqual(said.splitlines()[-1],
                         f"all {total} lines accounted for: {total - 3} moved, 0 repaired, 2 answered, 1 left out (move-left-out.md)")
        after = content(self.files())
        for table, expected_rows in expected.items():
            if table == "review":
                self.assertEqual(expected_rows - after[table], Counter(), table)
                self.assertEqual(sum((after[table] - expected_rows).values()), 1, table)
            else:
                self.assertEqual(expected_rows - after[table], Counter(), table)
        self.assertEqual(self.node("rule:refund-window"), {**ROW, "confidence": "heuristic"})
        self.assertEqual(latest_verdicts(self.rows())[KEY]["verdict"], "unresolved")
        self.assertIn("\n    half a row about the basket\n", (self.kb / "move-left-out.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
