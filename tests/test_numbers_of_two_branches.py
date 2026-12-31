"""Two branches of one knowledge base, joined with git: whose number stays, and that no row is lost."""

from __future__ import annotations

import time
import unittest

from gungye_wiki.domain import tsid
from gungye_wiki.domain.model import DumpFormatError, Rows
from gungye_wiki.domain.row_uids import first_key
from scripts import build, check, delete, migrate, restore
from scripts._wiring import load_kb_context
from tests import test_rows_of_two_branches as base
from tests.living_codec import read_rows, whole_state, write_rows

F, G, H = (f"node:function.shop/a.py#{name}" for name in "fgh")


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
        rows = read_rows(ctx.codec, str(ctx.dump_dir))
        shop = {"name": "shop", "kind": "code", "location": "https://example.com/shop", "main_branch": "main", "settings_json": "{}"}
        write_rows(ctx.codec, str(ctx.dump_dir), Rows({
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
        return whole_state(ctx.codec, str(ctx.dump_dir))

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
            write_rows(ctx.codec, str(ctx.dump_dir), now.rows)  # the next command that writes stores the order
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
                self.assertNotIn("private", out.replace(str(self.kb), ""))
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
        ctx = load_kb_context(str(self.kb), sources="skip")
        ev_file = "evidence_locator" if ctx.codec.dump_format == "sqldump-6" else "evidence"
        self.refused(ev_file, "the evidence [0-9A-Z]{13}")

    def given(self, *reviews: dict, first: str = F) -> dict:
        """What `write` takes: a function `first` and h, each with a proof."""
        return {"node": [function(first, "one"), function(H, "h")], "evidence": [proof(first, "one"), proof(H, "h")], "reviews": list(reviews)}

    def two_functions(self) -> None:
        """f with a review, and h."""
        self.write(**self.given(review(F, "of f")))
        self.commit("f and h")

    def rename_f_on_one(self) -> None:
        self.git("checkout", "-q", "-b", "one", "main")
        self.write(**self.given(review(G, "of f"), first=G), moved={G: [F]})
        self.commit("renamed")

    def on_two(self, *reviews: dict) -> None:
        self.git("checkout", "-q", "-b", "two", "main")
        self.write(**self.given(*reviews))
        self.commit("more reviews")

    def both_ways(self):
        """The state after each way of joining; the files are put back before the next one."""
        for into, other in (("one", "two"), ("two", "one")):
            self.merge(into, other)
            yield self.state()
            self.git("reset", "-q", "--hard")

    def store(self, rows: Rows) -> None:
        ctx = load_kb_context(str(self.kb), sources="skip")
        write_rows(ctx.codec, str(ctx.dump_dir), rows)

    def reviews(self, state) -> list[tuple[str, str]]:
        return sorted((r["row_key"], r["reason"]) for r in state.rows.table("review"))

    def test_a_review_that_a_rename_took_away_does_not_stay_at_the_old_name(self) -> None:
        self.two_functions()
        number = self.state().uids[("review", (F, 1))]
        self.rename_f_on_one()
        self.on_two(review(F, "of f"), review(H, "of h"))
        ends = []
        for now in self.both_ways():
            self.assertEqual(self.reviews(now), [(G, "of f"), (H, "of h")])
            self.assertEqual(now.uids[("review", (G, 1))], number)
            self.assertTrue(any("older place" in e for e in now.format_errors), now.format_errors)
            code, out = base.run(build, "--kb", str(self.kb))
            self.assertEqual(code, 0, out)
            self.store(now.rows)
            after = self.state()
            self.assertEqual((after.format_errors, after.rows.to_dict(), after.uids), ([], now.rows.to_dict(), now.uids))
            self.assertNotIn(F, (self.kb / "dumps" / "review.sql").read_text(encoding="utf-8"))
            ends.append((after.rows.to_dict(), after.uids))
        self.assertEqual(ends[0], ends[1])

    def test_a_new_review_at_the_old_name_is_not_dropped(self) -> None:
        self.two_functions()
        self.rename_f_on_one()
        self.on_two(review(F, "of f"), {**review(F, "late"), "round": 2})
        for now in self.both_ways():
            self.assertEqual(self.reviews(now), [(F, "late"), (G, "of f")])
            code, out = base.run(build, "--kb", str(self.kb))
            self.assertEqual(code, 1, out)
            self.assertIn(f"the row '{F}' is not in this knowledge base", out)

    def test_a_deletion_meets_new_reviews_and_restore_brings_every_one_back(self) -> None:
        self.two_functions()
        self.git("checkout", "-q", "-b", "one", "main")
        self.write(**self.given(review(F, "of f"), {**review(F, "of one"), "round": 2}))
        code, out = base.run(delete, F, "--reason", "gone", "--apply", "--kb", str(self.kb))
        self.assertEqual(code, 0, out)
        self.commit("f deleted")
        self.on_two(review(F, "of f"), {**review(F, "of two"), "round": 2}, review(H, "of h"))
        for now in self.both_ways():
            self.assertEqual(self.reviews(now), [(H, "of h")])
            self.store(now.rows)
            code, out = base.run(restore, F, "--apply", "--kb", str(self.kb))
            self.assertEqual(code, 0, out)
            after = self.state()
            self.assertEqual(self.reviews(after), [(F, "of f"), (F, "of one"), (F, "of two"), (H, "of h")])
            self.assertEqual(len(set(after.uids.values())), len(after.uids))
            code, out = base.run(build, "--kb", str(self.kb))
            self.assertEqual(code, 0, out)

    def test_a_missing_merge_line_of_a_numbered_kb_fails_the_check(self) -> None:
        path = self.kb / "dumps" / ".gitattributes"
        path.write_text(path.read_text(encoding="utf-8").replace("review.sql merge=union\n", ""), encoding="utf-8", newline="\n")
        out = base.run(check, "--kb", str(self.kb))[1]
        self.assertIn("FAIL C19_times_and_deletions dumps/.gitattributes lacks review.sql merge=union", out)
        self.assertIn("scripts/migrate.py --merge-lines", out)

    def test_the_merge_lines_are_filled_in_and_the_format_stays(self) -> None:
        path = self.kb / "dumps" / ".gitattributes"
        path.write_text(path.read_text(encoding="utf-8").replace("review.sql merge=union\n", ""), encoding="utf-8", newline="\n")

        def wiki() -> dict[str, bytes]:
            return {p.name: p.read_bytes() for p in (self.kb / "kb.toml", *(self.kb / "dumps").glob("*.sql"))}

        before = wiki()
        code, out = base.run(migrate, "--merge-lines", "--kb", str(self.kb))
        self.assertEqual((code, "filled in dumps/.gitattributes" in out), (0, True), out)
        self.assertIn("review.sql merge=union", path.read_text(encoding="utf-8").splitlines())
        self.assertEqual(wiki(), before)
        self.assertEqual(base.run(migrate, "--merge-lines", "--kb", str(self.kb)), (0, "ok migrate --merge-lines nothing to do\n"))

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
            # (1) git now stops in node.sql in both directions.
            self.assertEqual(self.git("checkout", "-q", "-B", f"{other}-into-{into}", into)[0], 0)
            code, out = self.git("merge", other)
            self.assertNotEqual(code, 0, out)
            stops = self.git("diff", "--name-only", "--diff-filter=U")[1].split()
            self.assertIn("dumps/node.sql", stops)

            # (2) Stripping conflict marks by hand is refused with both places (core and detail).
            for place in (self.kb / "dumps").glob("*.sql"):
                lines = place.read_text(encoding="utf-8").splitlines(keepends=True)
                place.write_text("".join(x for x in lines if not x.startswith(("<<<<<<< ", "=======", ">>>>>>> "))), encoding="utf-8", newline="\n")
            with self.assertRaisesRegex(DumpFormatError, r"node\.sql:\d+.*node_function\.sql:\d+"):
                self.state()

            # (3) migrate.py --merge yields the exact end state from both directions.
            self.git("merge", "--abort")
            self.git("reset", "--hard", "HEAD")
            self.git("clean", "-qfd")
            self.assertEqual(self.git("checkout", "-q", "-B", f"{other}-into-{into}", into)[0], 0)
            self.assertNotEqual(self.git("merge", other)[0], 0)
            side = "theirs" if into == "one" else "ours"
            m_code, m_out = base.run(migrate, "--merge", "--take", f"{F}={side}", "--apply", "--kb", str(self.kb))
            self.assertIn("ok migrate --merge applied", m_out)
            self.assertIn("ok build store=sqlite", m_out)
            self.assertIn(m_code, (0, 1), m_out)
            now = self.state()
            shared = old[("node", (F[5:],))]
            self.assertEqual(now.uids[("node", (G[5:],))], shared)
            self.assertEqual(now.uids[("node", (F[5:],))], tsid.from_key("node", first_key("node", function(F, "")), 1))
            self.assertEqual(now.uids[("evidence", (G, 1))], old[("evidence", (F, 1))])
            self.assertEqual([(e["row_key"], e["locator_json"]) for e in now.rows.table("evidence")], [(F, '{"path":"second"}'), (G, '{"path":"first"}')])
            self.assertIn((G, "of the first"), [(r["row_key"], r["reason"]) for r in now.rows.table("review")])
            self.assertIn((F, "of the second"), [(r["row_key"], r["reason"]) for r in now.rows.table("review")])
            self.assertEqual(len(set(now.uids.values())), len(now.uids))
            ends.append((now.rows.to_dict(), now.uids))
            code, out = base.run(build, "--kb", str(self.kb))
            self.assertEqual(code, 0, out)
            self.git("reset", "--hard", "HEAD")
        self.assertEqual(ends[0], ends[1])


if __name__ == "__main__":
    unittest.main()
