"""What a review refused stays refused, a refused call writes nothing, and only a reviewed content is shown as confirmed."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.application.gateway import record_row  # noqa: E402
from gungye_wiki.application.review_uc import count_review_items, next_review_item  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.redaction import Refusal, refuse_rows  # noqa: E402
from scripts import answer, check, promote, review  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from tests import test_confirmed_by, test_refuted  # noqa: E402
from tests.test_map_kb import run  # noqa: E402

CANCEL = test_refuted.CANCEL
ROW = f"node:{CANCEL}"
MASKED = "password = 'hunter2-Zq9xLw7'"


class Shop(unittest.TestCase):
    setUpClass = classmethod(test_refuted.TestRefutedRows.setUpClass.__func__)
    setUp = test_refuted.TestRefutedRows.setUp
    ok = test_refuted.TestRefutedRows.ok
    around = test_refuted.TestRefutedRows.around
    verdict = test_confirmed_by.TestWhoConfirmed.verdict
    shown = test_confirmed_by.TestWhoConfirmed.shown

    def rows(self) -> Rows:
        return self.codec().read(str(self.kb / "dumps"))

    def dumps(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in sorted((self.kb / "dumps").iterdir()) if p.is_file()}

    def codec(self, guard=None) -> WikiCodec:
        return WikiCodec(guard=guard)

    def write(self, rows: Rows) -> None:
        self.assertEqual(self.codec().write(str(self.kb / "dumps"), rows), ())

    def confirm(self) -> None:
        self.assertEqual(self.verdict("pass")[0], 0)
        self.ok(promote, ROW)

    def other_line(self) -> dict:
        """A cited line of the code that the row does not cite."""
        lines = self.rows().table("evidence")
        mine = {e["source"] + e["locator_json"] for e in lines if e["row_key"] == ROW}
        line = next(e for e in lines if e["kind"] == "code" and e["source"] + e["locator_json"] not in mine)
        return {k: line[k] for k in ("kind", "source", "locator_json", "anchor_json")}

    def cite(self) -> None:
        """One more piece of evidence, past the gateway."""
        rows = self.rows()
        last = max(int(e["seq"]) for e in rows.table("evidence") if e["row_key"] == ROW)
        rows.upsert("evidence", {**self.other_line(), "row_key": ROW, "seq": last + 1})
        self.write(rows)


class TestAskingAgain(Shop):
    def refused_after(self, verdict: str) -> None:
        self.assertEqual(self.verdict(verdict)[0], 0)
        before = self.dumps()
        code, _, err = self.verdict("pass")
        self.assertEqual(code, 1)
        for part in (ROW, verdict, "--by-person", "evidence"):
            self.assertIn(part, err)
        self.assertEqual(self.dumps(), before)
        self.assertEqual(run(promote.main, ROW, "--kb", str(self.kb))[0], 1)

    def test_a_model_cannot_pass_what_a_model_refuted(self) -> None:
        self.refused_after("refuted")

    def test_a_model_cannot_pass_what_a_model_left_open(self) -> None:
        self.refused_after("unresolved")

    def test_a_pass_before_the_refusal_does_not_help(self) -> None:
        self.assertEqual(self.verdict("pass")[0], 0)
        self.assertEqual(self.verdict("refuted")[0], 0)
        self.assertEqual(self.verdict("pass")[0], 1)

    def test_it_is_not_handed_out_again(self) -> None:
        waiting = count_review_items(self.rows())
        self.assertEqual(self.verdict("unresolved")[0], 0)
        self.assertEqual(count_review_items(self.rows()), waiting - 1)
        self.assertIsNone(next_review_item(self.rows(), {ROW}))
        said = self.ok(review, "next", "--row-key", ROW)
        self.assertIn("none", said)
        self.assertIn("unresolved", said)

    def test_a_person_still_decides(self) -> None:
        self.assertEqual(self.verdict("refuted")[0], 0)
        self.assertEqual(self.verdict("pass", ROW + "\n")[0], 0)
        self.ok(promote, ROW)
        self.assertEqual(self.shown(), {"person"})
        self.assertEqual(self.verdict("pass")[0], 0)

    def test_new_evidence_opens_it_and_the_old_content_stays_refused(self) -> None:
        self.assertEqual(self.verdict("refuted")[0], 0)
        old = self.rows().table("evidence")
        self.cite()
        self.assertIsNotNone(next_review_item(self.rows(), {ROW}))
        self.assertEqual(self.verdict("pass")[0], 0)
        rows = self.rows()
        rows.set_table("evidence", old)
        self.write(rows)
        self.assertEqual(self.verdict("pass")[0], 1)

    def test_a_pass_that_is_stored_after_a_refusal_promotes_nothing(self) -> None:
        self.assertEqual(self.verdict("refuted")[0], 0)
        rows = self.rows()
        last = next(r for r in rows.table("review") if r["row_key"] == ROW)
        rows.upsert("review", {**last, "round": int(last["round"]) + 1, "verdict": "pass"})
        self.write(rows)
        code, _, err = run(promote.main, ROW, "--kb", str(self.kb))
        self.assertEqual(code, 1)
        self.assertIn("refuted", err)


class TestARefusedCall(Shop):
    def refused_with(self, summary: str, guard=None) -> str:
        self.confirm()
        before = self.dumps()
        row = {**self.rows().get("node", (CANCEL,)), "origin": "agent", "confidence": "heuristic", "summary": summary}
        pack = load_kb_context(str(self.kb)).pack
        done = record_row(self.codec(guard), str(self.kb / "dumps"), pack, faults_of, "node", row, [self.other_line()], by_person=False)
        self.assertFalse(done.ok)
        self.assertEqual(self.dumps(), before)
        return done.error

    def test_a_masked_value_in_the_row_leaves_no_evidence_behind(self) -> None:
        self.assertIn("refused", self.refused_with(MASKED))

    def test_a_row_that_tells_of_another_kb_leaves_no_evidence_behind(self) -> None:
        refusal = Refusal("node", ROW, "-", "-", "names another knowledge base")
        said = self.refused_with("of a neighbour", lambda *_: {("node", (CANCEL,)): refusal})
        self.assertIn("another knowledge base", said)

    def test_a_write_of_many_rows_keeps_each_row_with_its_own_evidence(self) -> None:
        old, new = self.rows(), self.rows()
        new.upsert("node", {**new.get("node", (CANCEL,)), "origin": "agent", "summary": MASKED})  # a text of an original is masked instead
        mine = [e for e in new.table("evidence") if e["row_key"] == ROW]
        rest = [e for e in new.table("evidence") if e["row_key"] != ROW]
        new.set_table("evidence", [*rest, {**mine[0], "seq": 9}])
        other = next(n for n in new.table("node") if n["id"] != CANCEL)
        new.upsert("node", {**other, "summary": "fine"})
        kept, refused = refuse_rows(new, old)
        self.assertEqual([r.item for r in refused], [ROW])
        self.assertEqual([e for e in kept.table("evidence") if e["row_key"] == ROW], mine)
        self.assertEqual(kept.get("node", (CANCEL,)), old.get("node", (CANCEL,)))
        self.assertEqual(kept.get("node", (other["id"],))["summary"], "fine")


class TestShownAsConfirmed(Shop):
    def grades(self) -> dict[str, str]:
        packet = json.loads(self.ok(answer, "cancel_order", "--format", "json"))
        return {f["id"]: f["confidence"] for f in packet["facts"]}

    def test_only_what_was_reviewed(self) -> None:
        self.confirm()
        self.assertEqual(self.shown(), {"model"})
        before = self.grades()
        self.cite()
        self.assertNotEqual(run(check.main, "--kb", str(self.kb))[0], 0)
        self.assertEqual(self.shown(), {"heuristic"})
        self.assertEqual(self.shown(), {"heuristic"})  # from the kept view
        self.assertEqual(self.grades(), {**before, CANCEL: "heuristic"})
        self.assertIn(f"지금 내용은 검토를 통과한 적이 없어 `heuristic` 으로 취급 (덤프는 그대로): `{ROW}`", self.ok(answer, "cancel_order"))


if __name__ == "__main__":
    unittest.main()
