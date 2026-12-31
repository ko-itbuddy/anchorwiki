"""A plan that asks for a field nobody has, or compares unlike values, fails and says so: it is no empty answer."""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
import test_leads  # noqa: E402
from hosted import accept_places  # noqa: E402
from asking import decisions_in  # noqa: E402
from gungye_wiki.adapters.clock import SystemClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.application.query_uc import QueryOutcome, execute_query  # noqa: E402
from gungye_wiki.domain.logical_form import PlanStep, QueryPlan  # noqa: E402
from scripts import answer, build, fetch, query  # noqa: E402
from test_leads import PACK, small_kb  # noqa: E402

LIBRARY = ROOT / "examples" / "town-library"


def filtered(field: str, op: str, value: object) -> PlanStep:
    return PlanStep("Filter", {"var": "s", "field": field, "op": op, "value": value}, "f")


class PlanFieldsTest(unittest.TestCase):
    index = test_leads.LeadsTest.index

    def setUp(self) -> None:
        test_leads.LeadsTest.setUp(self)
        rows = small_kb([(f"rule.{i}", f"환불 {i}", "gizmo") for i in "abcd"])
        attrs = {
            "a": {"size": 10, "since": "2026-01-01"}, "b": {"size": 9, "since": None},
            "c": {"size": 100, "mixed": "x"}, "d": {"mixed": 1, "tags": ["x"]},
        }
        self.store = self.index(rows, "kb")
        for i, given in attrs.items():  # the pack knows no such attributes, and the index would refuse them
            rows.upsert("node", {**rows.get("node", (f"rule.{i}",)), "attrs_json": json.dumps(given)})
        by_id = self.store.by_id
        self.store.by_id = lambda table, ids: [r for i in sorted(ids) if (r := rows.get("node", (i,)))] if table == "node" else by_id(table, ids)

    def ask(self, *steps: PlanStep, text: str = "gizmo") -> QueryOutcome:
        plan = QueryPlan(text, (PlanStep("Seed", {}, "s"), *steps, PlanStep("Output", {"vars": [steps[-1].out]}, "o")))
        return execute_query(
            decisions=decisions_in(self.store, PACK),
            fs=LocalFS(), codec=WikiCodec(), store=self.store, clock=SystemClock(), pack=PACK, evidence_adapters={},
            kb_dir=str(self.folder), dump_dir=str(self.folder), check_store_fresh=False, plan=plan,
        )

    def ids(self, *steps: PlanStep) -> list[str]:
        done = self.ask(*steps)
        self.assertTrue(done.ok, done.errors)
        return [n["id"][-1] for n in done.bundle[steps[-1].out]["items"]]

    def refused(self, *steps: PlanStep) -> str:
        done = self.ask(*steps)
        self.assertEqual((done.ok, done.exit_code, done.rendered_text, len(done.errors)), (False, 2, "", 1))
        return done.errors[0]

    def test_a_field_that_no_row_has_fails_and_names_those_there_are(self) -> None:
        for step in (
            filtered("written_on", ">=", "2026-01-01"), PlanStep("Sort", {"var": "s", "field": "written_on"}, "f"),
            PlanStep("Count", {"var": "s", "by": "written_on"}, "f"),
        ):
            with self.subTest(step.op):
                said = self.refused(step)
                self.assertIn(f"{step.op} 'f': no row in hand has the field 'written_on'", said)
                for name in ("confidence", "id", "label", "mixed", "since", "size", "type"):
                    self.assertRegex(said, rf"\b{name}\b")
                self.assertNotIn("_json", said)

    def test_a_field_that_one_row_has_is_a_field(self) -> None:
        self.assertEqual(self.ids(filtered("since", ">=", "2026-01-01")), ["a"])
        self.assertEqual(self.ids(filtered("since", "<", "2026-01-01")), [])
        self.assertEqual(self.ids(filtered("since", "==", None)), ["b", "c", "d"])

    def test_without_a_row_in_hand_there_is_nothing_to_miss(self) -> None:
        for step in (
            filtered("written_on", "==", "x"), PlanStep("Sort", {"var": "s", "field": "written_on"}, "f"),
            PlanStep("Count", {"var": "s", "by": "written_on"}, "f"),
        ):
            done = self.ask(step, text="sprocket")
            self.assertTrue(done.ok, done.errors)
            self.assertEqual(done.bundle["f"]["items"], [])

    def test_unlike_values_fail(self) -> None:
        for op in ("==", "!=", "<", "<=", ">", ">="):
            with self.subTest(op):
                said = self.refused(filtered("size", op, "10"))
                self.assertIn("'size'", said)
                self.assertRegex(said, r"rule\.[abc] holds a number.* the plan gives a text")
        self.assertIn("holds a text", self.refused(filtered("since", "<", 2026)))
        self.assertIn("the plan gives true or false", self.refused(filtered("size", "==", True)))
        self.assertIn("the plan gives nothing", self.refused(filtered("size", "<", None)))
        self.assertIn("holds a list", self.refused(filtered("tags", "==", "x")))
        self.assertIn("'mixed'", self.refused(PlanStep("Sort", {"var": "s", "field": "mixed"}, "f")))
        self.assertIn("a list", self.refused(PlanStep("Sort", {"var": "s", "field": "tags"}, "f")))

    def test_like_values_compare_and_sort_as_what_they_are(self) -> None:
        self.assertEqual(self.ids(filtered("size", ">", 9.5)), ["a", "c"])
        self.assertEqual(self.ids(filtered("size", "==", 9)), ["b"])
        self.assertEqual(self.ids(filtered("size", "in", [9, 100])), ["b", "c"])
        self.assertEqual(self.ids(filtered("label", "contains", "환불 C")), ["c"])
        # 9 before 10; the row without a size last
        self.assertEqual(self.ids(PlanStep("Sort", {"var": "s", "field": "size"}, "f")), ["b", "a", "c", "d"])
        self.assertEqual(self.ids(PlanStep("Sort", {"var": "s", "field": "label"}, "f")), ["a", "b", "c", "d"])

    def test_a_step_that_says_too_little_or_an_unknown_comparison_fails(self) -> None:
        self.assertIn("'like'", self.refused(filtered("size", "like", 1)))
        self.assertIn("a list of values", self.refused(filtered("size", "in", 9)))
        self.assertIn("needs `field`", self.refused(PlanStep("Filter", {"var": "s", "op": "==", "value": 1}, "f")))
        self.assertIn("needs `value`", self.refused(PlanStep("Filter", {"var": "s", "field": "size", "op": "=="}, "f")))
        self.assertIn("needs `field`", self.refused(PlanStep("Sort", {"var": "s"}, "f")))


class PlanFieldsCommandTest(unittest.TestCase):
    """On a copy of the town library, whose rules are plain files."""

    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())) / "town-library"
        shutil.copytree(LIBRARY, self.home, ignore=shutil.ignore_patterns("kb.db*", ".state"))
        self.kb = self.home / "kb"
        accept_places(self, self.kb, self.home)
        for command in (fetch, build):
            done = self.run_command(command, "--kb", str(self.kb))
            self.assertEqual(done[0], 0, done)

    def run_command(self, command, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = command.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def ask(self, command, field: str, value: str = "2000-01-01") -> tuple[int, str, str]:
        plan = self.home / "plan.json"
        plan.write_text(json.dumps({"question": "이용규칙", "steps": [
            {"op": "Seed", "args": {"text": "이용규칙"}, "out": "s"},
            {"op": "Filter", "args": {"var": "s", "field": field, "op": ">=", "value": value}, "out": "f"},
            {"op": "Output", "args": {"vars": ["f"]}, "out": "o"},
        ]}), encoding="utf-8")
        return self.run_command(command, "이용규칙", "--kb", str(self.kb), "--plan", str(plan))

    def test_both_commands_end_with_2_and_print_no_answer(self) -> None:
        for command, name in ((query, "query"), (answer, "answer")):
            with self.subTest(name):
                done = self.ask(command, "effective_from")
                self.assertEqual(done[0], 0, done)
                code, out, err = self.ask(command, "written_on")
                self.assertEqual((code, out), (2, ""))
                self.assertIn(f"FAIL {name} Filter 'f': no row in hand has the field 'written_on'", err)
                self.assertIn("effective_from", err)

    def test_a_field_of_rows_that_are_stale_is_still_a_field(self) -> None:
        # Only the regulations have the field; the articles 3 and 7 stay as they are.
        for file, old in (("이용규칙.md", "기본 사항을 정한다."), ("개정-2025.md", "21일로 한다.")):
            path = self.home / "regulations" / file
            text = path.read_text(encoding="utf-8")
            self.assertIn(old, text)
            path.write_text(text.replace(old, "바뀐 글이다."), encoding="utf-8")
        self.assertIn("art.이용규칙.제3조", self.run_command(query, "이용규칙", "--kb", str(self.kb))[1])  # a row in hand
        code, out, err = self.ask(query, "effective_from")
        self.assertEqual(code, 0, err)
        self.assertIn("[f] 0 node(s)", out)
        self.assertEqual(self.ask(query, "written_on")[0], 2)

    def test_a_date_is_compared_with_a_date_only(self) -> None:
        code, _, err = self.ask(query, "effective_from", "soon")
        self.assertEqual(code, 2)
        self.assertIn("effective_from is a date, such as 2026-12-01; 'soon' is not", err)

    def test_a_declared_field_that_no_row_in_hand_has_set_is_a_field(self) -> None:
        code, out, err = self.ask(query, "owner_team")
        self.assertEqual((code, "[f] 0 node(s)" in out), (0, True), err)


if __name__ == "__main__":
    unittest.main()
