"""`migrate.py --format --answers`: every answer is checked against the line it answers before anything is exchanged."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.domain.row_hash import checked_by_person, latest_verdicts  # noqa: E402
from scripts import migrate  # noqa: E402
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
            code = migrate.main(["--format", "--answers", str(path), "--kb", str(self.kb)])
        return code, out.getvalue() + err.getvalue()

    def rows(self):  # noqa: ANN201
        return SqlDumpCodec().read(str(self.kb / "dumps"))

    def node(self, key: str) -> dict[str, Any]:
        return self.rows().by_key("node")[(key,)]


class RowAnswerTest(_Answered):
    def test_a_row_with_the_values_of_the_line_is_taken_as_heuristic(self) -> None:
        self.break_the_rule()
        total = self.total()
        self.look()

        code, said = self.answer({"1": {"row": ROW}})

        self.assertEqual(code, 0, said)
        self.assertIn('codec = "sqldump-4"', self.settings())
        self.assertEqual(self.node("rule:refund-window"), {**ROW, "confidence": "heuristic"})
        self.assertIn(f"\nreview these again: {KEY}\n", said)
        self.assertEqual(said.splitlines()[-1], f"all {total} lines accounted for: {total - 1} moved, 0 repaired, 1 answered")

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
        self.assertEqual(said.splitlines()[-1], f"all {total} lines accounted for: {total - 2} moved, 0 repaired, 2 answered")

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


if __name__ == "__main__":
    unittest.main()
