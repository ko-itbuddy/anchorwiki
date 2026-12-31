"""An answer is short enough to be read whole, and says how to get what it leaves out. The complete list of a name is never cut."""

from __future__ import annotations

import unittest
from dataclasses import replace

import tests  # noqa: F401 - settings of its own
from gungye_wiki.domain.answer_schema import ALL_EXCERPTS, EXCERPT_LINES, FRONT_ROWS, OTHER_RELATIONS, ROWS, AnswerPacket, CitedFact, EvidencePin, not_covered, render_answer_markdown


def fact(n: int, lines: int = 0) -> CitedFact:
    text = "\n".join(f"text {n}-{k}" for k in range(lines))
    return CitedFact(f"rule.r{n}", "policy_rule", f"r{n}", f"rule number {n}", "heuristic", (EvidencePin("docs", "doc", f"r{n}.md:1", "rev:1", excerpt=text),))


def edge(n: int) -> dict:
    return {"src": f"fn.a{n}", "rel": "calls", "dst": f"fn.b{n}", "confidence": "heuristic", "undecided": [], "drift_status": ""}


def said(facts=(), edges=(), all_rows: bool = False) -> str:
    return render_answer_markdown(AnswerPacket(question="who", kb="kb", synced_at="", store_fingerprint="", sync_mode="", sync_fetched=(), facts=tuple(facts), edges=tuple(edges), counts=()), all_rows)


class TestAnswerLength(unittest.TestCase):
    def test_the_best_rows_come_and_the_rest_is_counted_with_its_option(self) -> None:
        facts = [fact(n) for n in range(ROWS + 7)]
        short = said(facts)
        self.assertEqual(sum(f"`rule.r{n}`" in short for n in range(ROWS + 7)), ROWS)
        self.assertIn(f"`rule.r{ROWS - 1}`", short)
        self.assertIn("left out: 7 row(s), --all-rows shows them", short)
        whole = said(facts, all_rows=True)
        self.assertIn(f"`rule.r{ROWS + 6}`", whole)
        self.assertNotIn("--all-rows", whole)

    def test_nothing_is_said_when_nothing_is_left_out(self) -> None:
        self.assertNotIn("--all-rows", said([fact(n) for n in range(ROWS)]))

    def test_relations_of_other_rows_are_counted_the_same_way(self) -> None:
        edges = [edge(n) for n in range(OTHER_RELATIONS + 3)]
        self.assertRegex(said([fact(1)], edges), r"left out: 3 more relation\(s\)\)\. 같은 명령에 `--all-rows`")
        self.assertIn(f"`fn.a{OTHER_RELATIONS + 2}`", said([fact(1)], edges, all_rows=True))

    def test_a_passage_stands_whole_and_a_long_one_says_that_it_is_cut(self) -> None:
        self.assertIn("text 1-29", said([fact(1, 30)]))
        self.assertNotIn("(cut:", said([fact(1, 30)]))
        long = said([fact(1, EXCERPT_LINES + 5)])
        self.assertIn(f"(cut: {EXCERPT_LINES} of {EXCERPT_LINES + 5} lines)", long)
        self.assertNotIn(f"text 1-{EXCERPT_LINES}\n", long)

    def test_many_long_passages_have_one_limit_together(self) -> None:
        many = said([fact(n, 60) for n in range(10)])
        lines = many.count("> text ")
        self.assertLessEqual(lines, ALL_EXCERPTS + 6 * 6)
        self.assertEqual(many.count("(cut:"), 10)
        for n in range(10):
            self.assertIn(f"text {n}-5", many)  # the first lines of each stay

    def test_rows_that_may_not_answer_keep_their_place_and_leave_out_the_rest(self) -> None:
        facts, edges = [fact(n, 60) for n in range(ROWS + 1)], [edge(1)]  # so many rows that none stands out
        short, whole = said(facts, edges), said(facts, edges, all_rows=True)
        self.assertEqual(sum(f"`rule.r{n}`" in short for n in range(ROWS + 1)), ROWS)
        self.assertNotIn("`fn.a1`", short)
        self.assertIn(f"관계 1건 중 0건 표시 (0/1). 맞은 행이 {ROWS}건을 넘어 생략함. 같은 명령에 `--all-rows`", short)
        self.assertIn("`fn.a1`", whole)
        self.assertIn("text 0-39", short)
        self.assertNotIn("text 1-6\n", short)
        self.assertIn("text 1-39", whole)

    def test_a_word_that_is_nowhere_does_not_send_to_the_originals_by_itself(self) -> None:
        packet = AnswerPacket(question="who", kb="kb", synced_at="", store_fingerprint="", sync_mode="", sync_fetched=(), facts=(fact(1),), edges=(), missing=("handled",))
        self.assertIsNone(not_covered(packet))
        self.assertEqual(not_covered(replace(packet, result="weak")), ("handled",))

    def test_the_best_rows_come_with_their_excerpts_before_all_others(self) -> None:
        text = said([fact(n, 2) for n in range(FRONT_ROWS + 2)])
        front, behind = text.split("## 5a. ")
        for n in range(FRONT_ROWS + 2):
            here, other = (front, behind) if n < FRONT_ROWS else (behind, front)
            for part in (f"`rule.r{n}`", f"text {n}-1"):
                self.assertIn(part, here)
                self.assertNotIn(part, other)
        self.assertIn("the next 2 row(s) stand in 5a", front)
        self.assertNotIn("5a", said([fact(n) for n in range(FRONT_ROWS)]))

    def test_an_answer_with_one_sure_row_is_short(self) -> None:
        self.assertLess(len(said([fact(1, 12)])), 4000)

    def test_a_best_row_that_holds_a_third_of_the_question_or_less_is_not_sure(self) -> None:
        def asked(holds: int, lacks: int) -> tuple[str, ...] | None:
            row = replace(fact(1), holds=tuple(f"h{n}" for n in range(holds)), lacks=tuple(f"l{n}" for n in range(lacks)))
            return not_covered(AnswerPacket(question="who", kb="kb", synced_at="", store_fingerprint="", sync_mode="", sync_fetched=(), facts=(row,), edges=()))
        self.assertEqual(asked(1, 2), ("l0", "l1"))
        self.assertIsNone(asked(2, 3))
        self.assertIsNone(asked(0, 0))  # found by its name or by a filter, not by words


if __name__ == "__main__":
    unittest.main()
