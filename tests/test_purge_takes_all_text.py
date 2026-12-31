"""After a purge no file of the dumps holds a word of the row, whichever deletion had kept it."""

from __future__ import annotations

import json
import unittest

from gungye_wiki.adapters.codec.sqldump6 import parse_insert
from gungye_wiki.application.removal_uc import delete_rows, purge_rows
from gungye_wiki.application.times_check_uc import _wrong
from tests import test_deletion as d
from tests.living_codec import read_rows, whole_state, write_rows

A, X, AX = "node:a", d.X, d.key_of("a>x")
QUOTE, REVIEW, WHY = "quincequote", "quincereview", "quincereason"  # of the relation
NODE_QUOTE, LABEL = "quincenode", "quincelabel"


def quoted(key: str, word: str) -> dict:
    return {**d.proof(key), "locator_json": json.dumps({"doc_id": "a.md", "section": word, "paragraph": 1})}


class Purge(d._KB):
    def setUp(self) -> None:
        super().setUp()
        self.start(edges="a>x a>m", evidence=[quoted(X, NODE_QUOTE), quoted(AX, QUOTE), quoted(d.key_of("a>m"), "kept")])
        rows = read_rows(self.codec, self.dumps)
        rows.upsert("node", {**rows.get("node", ("x",)), "label": LABEL})
        rows.upsert("review", {**d.verdict(AX, 1), "reason": REVIEW})
        write_rows(self.codec, self.dumps, rows)

    def go(self, *steps: tuple[str, str]) -> None:
        for what, key in steps:
            if what == "delete":
                self.done(delete_rows(self.codec, self.dumps, d.PACK, self.clock, [key], reason=WHY, apply=True))
            else:
                getattr(self, what)(key)

    def left(self, *words: str) -> dict[str, list[str]]:
        """Where each word stands: the file of the table, also for a file that holds parts of its rows."""
        def table(name: str) -> str:
            return next((f"{whole}.sql" for whole in ("deleted_row", "evidence") if name.startswith(f"{whole}_")), name)

        found = {w: sorted({table(name) for name, text in self.files().items() if w.encode() in text}) for w in words}
        return {w: names for w, names in found.items() if names}

    def test_a_purged_node_takes_what_older_deletions_hold_of_its_relations(self) -> None:
        for name, steps in {
            "the relation was restored": [("delete", AX), ("restore", AX)],
            "the relation is deleted": [("delete", AX)],
            "the other end was restored": [("delete", A), ("restore", A)],
            "the node itself was restored": [("delete", X), ("restore", X)],
        }.items():
            with self.subTest(name):
                self.setUp()
                self.go(*steps, ("delete", X), ("purge", X))
                words = (QUOTE, REVIEW, NODE_QUOTE, LABEL) if "other end" in name else (QUOTE, REVIEW, NODE_QUOTE, LABEL, WHY)
                self.assertEqual(self.left(*words), {})
                self.assertEqual(whole_state(self.codec, self.dumps).deletions.unclean(), [])
                self.assertIn("evidence.sql", self.left("kept")["kept"])

    def test_a_purged_relation_is_taken_out_of_the_deletions_of_its_ends(self) -> None:
        self.go(("delete", X), ("restore", X), ("delete", AX), ("purge", AX))
        self.assertEqual(self.left(QUOTE, REVIEW), {})
        rows = read_rows(self.codec, self.dumps)
        self.assertIsNotNone(rows.get("node", ("x",)))
        self.assertIsNone(rows.get("edge", ("a", "imports", "x")))
        self.go(("delete", X), ("restore", X))  # and the node comes back as before, without the relation
        self.assertIsNotNone(read_rows(self.codec, self.dumps).get("node", ("x",)))
        self.assertIsNone(read_rows(self.codec, self.dumps).get("edge", ("a", "imports", "x")))

    def test_older_text_of_a_live_relation_goes_and_the_row_stays(self) -> None:
        self.go(("delete", X), ("restore", X), ("delete", AX), ("restore", AX), ("purge", AX))
        self.assertEqual(self.left(QUOTE, REVIEW), {QUOTE: ["evidence.sql"]})

    def test_what_a_deletion_in_force_holds_can_still_be_restored(self) -> None:
        self.go(("delete", AX), ("restore", AX), ("delete", X), ("purge", AX), ("restore", X))
        self.assertIn("evidence.sql", self.left(QUOTE)[QUOTE])
        self.assertIsNotNone(read_rows(self.codec, self.dumps).get("edge", ("a", "imports", "x")))

    def test_text_that_was_left_or_that_a_branch_brings_back_goes_with_the_next_write(self) -> None:
        self.go(("delete", AX), ("restore", AX), ("delete", A), ("restore", A), ("delete", X))
        before = {name: text.decode().splitlines() for name, text in self.files().items() if name.startswith("deleted_row")}
        self.go(("purge", X))
        other = [line for line in before.pop("deleted_row.sql") if '"node:x"' not in line and "'node:x'" not in line]
        numbers = {parse_insert(line, "deleted_row")["uid"] for line in other}
        parts = {name: [line for line in lines if parse_insert(line, name.removesuffix(".sql"))["deleted_row_uid"] in numbers]
                 for name, lines in before.items()}
        for name, back in {"deleted_row.sql": other, **parts}.items():  # a merge brings the lines of the other side back, file by file
            now = self.files().get(name, b"").decode().splitlines()
            (self.kb / "dumps" / name).write_text("\n".join(sorted({*now, *back})) + "\n", encoding="utf-8", newline="\n")
        self.assertIn(QUOTE, self.left(QUOTE))
        found = whole_state(self.codec, self.dumps).deletions
        self.assertEqual(found.unclean(), [AX, A])
        self.assertNotIn(QUOTE, str(list(found.held())))
        told = "\n".join(_wrong(whole_state(self.codec, self.dumps)))
        for key in (A, AX):
            self.assertIn(f"the deletions of {key} still hold text that a purge took", told)
        write_rows(self.codec, self.dumps, read_rows(self.codec, self.dumps))
        self.assertEqual(self.left(QUOTE, REVIEW, LABEL), {})
        self.assertEqual(whole_state(self.codec, self.dumps).deletions.unclean(), [])

    def test_the_trial_names_the_relations_that_go_with_it(self) -> None:
        self.go(("delete", AX), ("restore", AX), ("delete", X))
        self.assertIn(AX, purge_rows(self.codec, self.dumps, self.clock, [X]).with_them)


if __name__ == "__main__":
    unittest.main()
