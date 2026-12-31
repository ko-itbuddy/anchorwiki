"""A number that a row already uses replaces nothing: evidence and reviews keep what they say, and the next free number is named."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402,F401
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.application.gateway import record_row  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from test_fresh_read import GitKBCase, commit_push, git  # noqa: E402

PAY = "def total(prices):\n    return sum(prices)\n\n\ndef charge(order):\n    amount = total(order.prices)\n    return amount\n"
KEY = "node:mod.pay"
NODE = {"id": "mod.pay", "type": "module", "label": "pay", "summary": "payments", "attrs_json": json.dumps({"language": "python", "path": "pay.py"}),
        "origin": "agent", "confidence": "heuristic"}
COLUMNS = ("kind", "source", "locator_json", "anchor_json")


class NumbersStay(GitKBCase):
    def setUp(self) -> None:
        super().setUp()
        commit_push(self.author, {"code/pay.py": PAY}, "code")
        git(self.user, "pull", "-q", "origin", "main")
        self.ok("add_source", "app", str(self.user / "code"), "--kind", "code", "--branch", "main")
        self.ok("record", "node", "--json", json.dumps(NODE), "--evidence", "app:pay.py:5-7")

    def pieces(self) -> dict[int, dict]:
        ctx = load_kb_context(str(self.kb), sources="skip")
        with ctx.codec.look(str(ctx.dump_dir)) as seen:
            return {int(e["seq"]): e for e in seen.find("evidence", row_key=KEY)}

    def lines_of(self) -> dict[int, tuple[int, int]]:
        return {seq: (where["line"], where["line_end"]) for seq, e in self.pieces().items() if (where := json.loads(e["locator_json"]))}

    def other(self) -> dict:
        """Sound evidence for other lines, as it is stored."""
        self.ok("record", "node", "--json", json.dumps({**NODE, "id": "mod.other", "label": "other"}), "--evidence", "app:pay.py:1-2")
        ctx = load_kb_context(str(self.kb), sources="skip")
        with ctx.codec.look(str(ctx.dump_dir)) as seen:
            return {c: seen.find("evidence", row_key="node:mod.other")[0][c] for c in COLUMNS}

    def record(self, seq: int, piece: dict) -> subprocess.CompletedProcess[str]:
        return self.cli("record", "evidence", "--json", json.dumps({"row_key": KEY, "seq": seq, **piece}))

    def test_a_number_that_is_taken_is_refused_and_the_free_one_named(self) -> None:
        other, before = self.other(), self.pieces()
        done = self.record(1, other)
        self.assertEqual((done.returncode, self.pieces()), (1, before))
        for part in (KEY, "next free number is 2", "--instead-of"):
            self.assertIn(part, done.stderr)
        self.assertEqual(self.record(2, other).returncode, 0)
        self.assertEqual(self.lines_of(), {1: (5, 7), 2: (1, 2)})
        self.assertIn("next free number is 3", self.record(2, {c: before[1][c] for c in COLUMNS}).stderr)

    def test_the_same_evidence_again_is_taken_and_changes_nothing(self) -> None:
        before = self.pieces()
        done = self.record(1, {c: before[1][c] for c in COLUMNS})
        self.assertEqual((done.returncode, self.pieces()), (0, before), done.stderr)
        self.assertNotIn("replaced", done.stdout)

    def test_a_number_given_with_the_row_or_in_a_file_replaces_nothing_either(self) -> None:
        other, before = {"seq": 1, **self.other()}, self.pieces()
        done = self.cli("record", "node", "--json", json.dumps(NODE), "--evidence", json.dumps(other))
        self.assertEqual((done.returncode, self.pieces()), (1, before))
        self.assertIn("next free number is 2", done.stderr)
        file = self.tmp / "rows.jsonl"
        file.write_text("\n".join(json.dumps({"table": "evidence", "row": {"row_key": KEY, **other, "seq": seq}}) for seq in (2, 1)), encoding="utf-8")
        done = self.cli("record", "many", "--file", str(file))
        self.assertEqual((done.returncode, self.pieces()), (1, before))
        self.assertIn("line 2: ", done.stderr)
        self.assertIn("next free number is 3", done.stderr)

    def test_evidence_is_compared_with_the_original(self) -> None:
        done = self.record(2, {**self.other(), "anchor_json": "{}"})
        self.assertEqual((done.returncode, set(self.pieces())), (1, {1}))
        self.assertIn("evidence is changed at the source", done.stderr)

    def test_what_has_changed_goes_by_the_way_that_compares(self) -> None:
        commit_push(self.author, {"code/pay.py": PAY.replace("return amount", "return amount + 1")}, "changed")
        self.ok("fetch")
        self.assertEqual(self.record(1, self.other()).returncode, 1)
        self.ok("record", "node", "--json", json.dumps(NODE), "--evidence", "app:pay.py:1-2", "--instead-of", "1")
        self.assertEqual(set(self.lines_of().values()), {(1, 2)})

    def test_a_round_of_a_review_replaces_none(self) -> None:
        ctx = load_kb_context(str(self.kb), sources="skip")
        given = {"row_key": KEY, "round": 1, "verdict": "refuted", "row_sha256": "0" * 64, "reason": "read it", "reviewer_checklist_version": "1",
                 "reviewed_at": "2026-12-02T00:00:00+00:00"}
        write = lambda row: record_row(ctx.codec, str(ctx.dump_dir), ctx.pack, faults_of, "review", row)  # noqa: E731
        self.assertTrue(write(given).ok)
        done = write({**given, "verdict": "pass"})
        self.assertFalse(done.ok)
        self.assertIn("next free number is 2", done.error)


if __name__ == "__main__":
    unittest.main()
