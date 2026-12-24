"""Two branches of one knowledge base, joined with git: whose number stays, and that no row is lost."""

from __future__ import annotations

import time
import unittest

from kagkit.domain import tsid
from kagkit.domain.model import DumpFormatError, Rows
from kagkit.domain.row_uids import first_key
from scripts import build, check
from scripts._wiring import load_kb_context
from tests import test_rows_of_two_branches as base

F, G = "node:function.shop/a.py#f", "node:function.shop/a.py#g"


def function(key: str, summary: str) -> dict:
    name = key.removeprefix("node:")
    return {"id": name, "type": "function", "label": name[-1], "summary": summary,
            "attrs_json": '{"path":"a.py","symbol":"%s","language":"python"}' % name[-1], "origin": "extract", "confidence": "heuristic"}


def proof(key: str, text: str) -> dict:
    return {"row_key": key, "seq": 1, "kind": "code", "source": "shop", "locator_json": '{"path":"%s"}' % text, "anchor_json": "{}"}


def review(key: str, reason: str) -> dict:
    return {"row_key": key, "round": 1, "verdict": "unresolved", "row_sha256": "0" * 64, "reason": reason,
            "reviewer_checklist_version": "t", "reviewed_at": "2026-12-01T00:00:00+00:00"}


class NumbersOfTwoBranches(unittest.TestCase):
    setUp, git, commit = base.TwoBranches.setUp, base.TwoBranches.git, base.TwoBranches.commit

    def write(self, node: list, evidence: list, reviews: list, moved: dict | None = None) -> None:
        ctx = load_kb_context(str(self.kb), sources="skip")
        rows = ctx.codec.read(str(ctx.dump_dir))
        shop = {"name": "shop", "kind": "code", "location": "https://example.com/shop", "main_branch": "main", "settings_json": "{}"}
        ctx.codec.write(str(ctx.dump_dir), Rows({
            **{t: rows.table(t) for t in rows.to_dict()}, "source": [shop], "node": node, "evidence": evidence, "review": reviews}), moved=moved)

    def join(self, into: str, other: str) -> None:
        self.git("checkout", "-q", "-B", f"{other}-into-{into}", into)
        if self.git("merge", other)[0]:  # a person keeps the lines of both
            for place in (self.kb / "dumps").glob("*.sql"):
                lines = place.read_text(encoding="utf-8").splitlines(keepends=True)
                place.write_text("".join(x for x in lines if not x.startswith(("<<<<<<< ", "=======", ">>>>>>> "))), encoding="utf-8", newline="\n")
        self.commit("joined")

    def state(self):
        ctx = load_kb_context(str(self.kb), sources="skip")
        return ctx.codec.load(str(ctx.dump_dir))

    def two_branches(self, one: dict, two: dict) -> None:
        """Each writes on a branch of its own what `write` takes."""
        for name, what in (("one", one), ("two", two)):
            self.git("checkout", "-q", "-b", name, "main")
            self.write(**what)
            self.commit(name)
            time.sleep(1.1)  # so that the two branches write other times

    def merge(self, into: str, other: str) -> None:
        """git joins them by itself."""
        self.git("checkout", "-q", "-B", f"{other}-into-{into}", into)
        code, out = self.git("merge", "--no-edit", other)
        self.assertEqual(code, 0, out)

    def test_both_record_the_same_new_function_and_every_row_is_there_once(self) -> None:
        same = {"node": [function(F, "one")], "evidence": [proof(F, "one")], "reviews": []}
        self.two_branches(same, same)
        ends = []
        for into, other in (("one", "two"), ("two", "one")):
            self.merge(into, other)
            now = self.state()
            self.assertEqual({t: len(now.rows.table(t)) for t in ("source", "node", "evidence")}, {"source": 1, "node": 1, "evidence": 1})
            self.assertEqual(now.format_errors, [])
            self.assertEqual(len(set(now.uids.values())), len(now.uids))
            ends.append((now.rows.to_dict(), now.uids))
        self.assertEqual(ends[0], ends[1])

    def test_a_review_from_each_branch_is_joined_by_git_itself(self) -> None:
        self.write([function(F, "one")], [proof(F, "one")], [])
        self.commit("f")
        both = {"node": [function(F, "one")], "evidence": [proof(F, "one")]}
        self.two_branches({**both, "reviews": [review(F, "of one")]}, {**both, "reviews": [{**review(F, "of two"), "verdict": "refuted"}]})
        ends = []
        for into, other in (("one", "two"), ("two", "one")):
            self.merge(into, other)
            now = self.state()
            self.assertEqual([(r["round"], r["reason"]) for r in now.rows.table("review")], [(1, "of one"), (2, "of two")])
            self.assertEqual(len(set(now.uids.values())), len(now.uids))
            ends.append((now.rows.to_dict(), now.uids))
            code, out = base.run(build, "--kb", str(self.kb))
            self.assertEqual(code, 0, out)
            ctx = load_kb_context(str(self.kb), sources="skip")
            ctx.codec.write(str(ctx.dump_dir), now.rows)  # the next command that writes stores the order
            after = self.state()
            self.assertEqual((after.format_errors, after.rows.to_dict(), after.uids), ([], *ends[-1]))
            self.git("checkout", "-q", "--", ".")
        self.assertEqual(ends[0], ends[1])

    def refused(self, table: str, words: str) -> None:
        """Both sides are named by their lines; what they wrote is not repeated, and no file is changed."""
        for into, other in (("one", "two"), ("two", "one")):
            self.git("checkout", "-q", "-B", f"{other}-into-{into}", into)
            self.assertNotEqual(self.git("merge", other)[0], 0)
            for place in (self.kb / "dumps").glob("*.sql"):  # a person keeps the lines of both
                lines = place.read_text(encoding="utf-8").splitlines(keepends=True)
                place.write_text("".join(x for x in lines if not x.startswith(("<<<<<<< ", "=======", ">>>>>>> "))), encoding="utf-8", newline="\n")
            before = {p.name: p.read_bytes() for p in (self.kb / "dumps").glob("*.sql")}
            with self.assertRaisesRegex(DumpFormatError, rf"{table}\.sql: lines \d+ and \d+ are both {words}"):
                self.state()
            for script in (build, check):
                code, out = base.run(script, "--kb", str(self.kb))
                self.assertEqual(code, 1, out)
                self.assertNotIn("private", out)
                self.assertNotIn("Traceback", out)
            self.assertEqual({p.name: p.read_bytes() for p in (self.kb / "dumps").glob("*.sql")}, before)
            self.commit("left as it is")

    def test_a_row_that_both_wrote_differently_is_refused(self) -> None:
        self.two_branches(
            {"node": [function(F, "private words")], "evidence": [proof(F, "one")], "reviews": []},
            {"node": [function(F, "other private words")], "evidence": [proof(F, "one")], "reviews": []})
        self.refused("node", "'function\\.shop/a\\.py#f'")

    def test_one_piece_of_evidence_that_both_changed_differently_is_refused(self) -> None:
        self.write([function(F, "one")], [proof(F, "first")], [])
        self.commit("f")
        both = {"node": [function(F, "one")], "reviews": []}
        self.two_branches({**both, "evidence": [proof(F, "private-one")]}, {**both, "evidence": [proof(F, "private-two")]})
        self.refused("evidence", "the evidence [0-9A-Z]{13}")

    def test_a_renamed_function_meets_a_new_one_under_its_old_name(self) -> None:
        self.write([function(F, "the first")], [proof(F, "first")], [review(F, "of the first")])
        self.commit("f")
        old = self.state().uids
        self.git("checkout", "-q", "-b", "one", "main")
        self.write([function(G, "the first")], [proof(G, "first")], [review(G, "of the first")], moved={G: [F]})
        self.commit("renamed")
        self.git("checkout", "-q", "-b", "two", "main")
        self.write([function(F, "the second")], [proof(F, "second")], [review(F, "of the second")])
        self.commit("another f")
        ends = []
        for into, other in (("one", "two"), ("two", "one")):
            self.join(into, other)
            now = self.state()
            shared = old[("node", (F[5:],))]
            self.assertEqual(now.uids[("node", (G[5:],))], shared)
            self.assertEqual(now.uids[("node", (F[5:],))], tsid.from_key("node", first_key("node", function(F, "")), 1))
            self.assertEqual(now.uids[("evidence", (G, 1))], old[("evidence", (F, 1))])
            self.assertEqual([(e["row_key"], e["locator_json"]) for e in now.rows.table("evidence")], [(F, '{"path":"second"}'), (G, '{"path":"first"}')])
            self.assertIn((G, "of the first"), [(r["row_key"], r["reason"]) for r in now.rows.table("review")])
            self.assertIn((F, "of the second"), [(r["row_key"], r["reason"]) for r in now.rows.table("review")])
            self.assertTrue(any(tsid.to_text(shared) in e and G in e for e in now.format_errors), now.format_errors)
            self.assertEqual(len(set(now.uids.values())), len(now.uids))
            ends.append((now.rows.to_dict(), now.uids))
            code, out = base.run(build, "--kb", str(self.kb))
            self.assertEqual(code, 0, out)
        self.assertEqual(ends[0], ends[1])


if __name__ == "__main__":
    unittest.main()
