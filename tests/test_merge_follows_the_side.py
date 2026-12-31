"""Every kind of row that can hang on another, joined with each answer: what hangs on a row goes or stays with it, and an answer has its effect."""

from __future__ import annotations

import unittest
from itertools import product
from typing import Any
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.domain.alignment import OWN_WORDS
from gungye_wiki.domain.model import Rows, row_pk_tuple
from gungye_wiki.domain.removal import Deletions, take_out
from gungye_wiki.domain.row_hash import compute_row_sha256, deciding, key_as_said
from gungye_wiki.domain.row_merge import GONE, TIME, Joined, Side, join, unknown_answers
from gungye_wiki.domain.row_uids import NUMBERED
from gungye_wiki.domain.stored_tables import REFERENCES
from tests import test_row_merge
from tests.test_row_merge import BASE, Edit, F, H, Tables, edge, node, plus, proof, review, says, without

FREE = {"confidence": "heuristic"}
WORDS = {"evidence": "", **FREE}


def passage(name: str, source: str = "s", parent: str | None = None) -> dict[str, Any]:
    return {"chunk_id": name, "source": source, "locator_json": "{}", "anchor_json": "{}", "parent_id": parent, "text": None}


# (table, column) -> (the key of the row that it names, a row that hangs on it, a column of that row that a person can change).
HANGS: dict[tuple[str, str], tuple[str, dict[str, Any], tuple[str, str] | None]] = {
    ("edge", "src"): (F, edge(F, H), ("confidence", "tool")),
    ("edge", "dst"): (F, edge(H, F), ("confidence", "tool")),
    ("evidence", "row_key"): (F, proof(F, 2, "b.py"), ("locator_json", '{"line":1,"path":"z.py"}')),
    ("evidence", "source"): ("source:s2", {**proof(H, 2, "b.py"), "source": "s2"}, ("locator_json", '{"line":1,"path":"z.py"}')),
    ("chunk", "source"): ("source:s2", passage("c9", "s2"), ("anchor_json", '{"a":1}')),
    ("chunk", "parent_id"): ("chunk:c0", passage("c9", "s", "c0"), ("anchor_json", '{"a":1}')),
    ("chunk_node", "chunk_id"): ("chunk:c0", {"chunk_id": "c0", "node_id": H[5:], "origin": "agent", **FREE}, ("confidence", "tool")),
    ("chunk_node", "node_id"): (F, {"chunk_id": "c1", "node_id": F[5:], "origin": "agent", **FREE}, ("confidence", "tool")),
    ("concept_rel", "src"): ("concept:k0", {"src": "k0", "rel": "isA", "dst": "k1", **WORDS}, ("confidence", "tool")),
    ("concept_rel", "dst"): ("concept:k0", {"src": "k1", "rel": "isA", "dst": "k0", **WORDS}, ("confidence", "tool")),
    ("term", "concept"): ("concept:k0", {"term": "money", "concept": "k0", "origin": "agent", **WORDS}, ("confidence", "tool")),
    ("node_concept", "node_id"): (F, {"node_id": F[5:], "concept": "k1", **WORDS}, ("confidence", "tool")),
    ("node_concept", "concept"): ("concept:k0", {"node_id": H[5:], "concept": "k0", **WORDS}, ("confidence", "tool")),
    ("review", "row_key"): (F, review(F, "of two", 2), None),
    ("former_name", "node"): (F, {"name": "fn.old", "node": F[5:]}, None),
}
MORE: Tables = {
    **BASE, "source": [*BASE["source"], {**BASE["source"][0], "name": "s2"}], "chunk": [passage("c0"), passage("c1")],
    "concept": [{"key": key, "phrase": key, **FREE} for key in ("k0", "k1")],
}


def key_of_row(table: str, row: dict[str, Any]) -> str:
    return str(row["row_key"]) if table in NUMBERED else key_as_said(table, row)


def place(table: str, row: dict[str, Any]) -> tuple[Any, ...]:
    return (row["row_key"], row.get("locator_json"), row.get("reason")) if table in NUMBERED else row_pk_tuple(table, row)


def drop(key: str) -> Edit:
    """The row of this key and all that hangs on it, as far as the common rows have it."""
    if key.startswith("node:"):
        return without(key)
    kind, _, name = key.partition(":")
    return lambda t: t.update({kind: [row for row in t[kind] if name != row[{"source": "name", "chunk": "chunk_id", "concept": "key"}[kind]]]})


def drop_row(table: str, wanted: dict[str, Any]) -> Edit:
    return lambda t: t.update({table: [row for row in t[table] if place(table, row) != place(table, wanted)]})


def change(table: str, wanted: dict[str, Any], column: str, value: str) -> Edit:
    return lambda t: t.update({table: [{**row, column: value} if place(table, row) == place(table, wanted) else row for row in t[table]]})


class Case(test_row_merge.Case):
    base = MORE

    def side(self, *edits: Edit, **more: Any) -> Side:
        with mock.patch.object(test_row_merge, "BASE", self.base):
            return super().side(*edits, **more)

    def answered(self, one: Side, two: Side, chosen: dict[str, str], *bases: Side) -> Joined:
        found = join(bases or [self.side()], one, two, chosen)
        self.assertEqual((found.open, unknown_answers(found, chosen)), ({}, []))
        return found

    def asked_until_done(self, one: Side, two: Side, wanted: dict[str, str]) -> tuple[Joined, dict[str, str]]:
        """As a person does it: every question that comes is answered, until none is open. An answer can bring the next one."""
        chosen: dict[str, str] = {}
        while (found := join([self.side()], one, two, chosen)).open:
            self.assertFalse(found.open.keys() & chosen.keys())
            chosen |= {key: wanted[key] for key in found.open}
        self.assertEqual(unknown_answers(found, chosen), [])
        return found, chosen

    def shows(self, joined: Joined, table: str, row: dict[str, Any]) -> bool:
        seen = take_out(Rows({of: [r for r, _ in held] for of, held in joined.rows.items()}), Deletions(joined.lines[GONE]).keys())[0]
        return place(table, row) in {place(table, r) for r in seen.table(table)}

    def has(self, joined: Joined, key: str) -> bool:
        kind = key.partition(":")[0]
        row = {"source": {"name": key[7:]}, "chunk": {"chunk_id": key[6:]}, "concept": {"key": key[8:]}, "node": {"id": key[5:]}}[kind]
        return self.shows(joined, kind, row)


class EveryKind(Case):
    def test_no_kind_is_missing_here(self) -> None:
        self.assertEqual(set(HANGS), {(table, column) for table, columns in REFERENCES.items() for column in columns})

    def ways(self, key: str) -> list[tuple[str, ...]]:
        """A tool or a hand takes a row away without a line; `delete.py` leaves one, and only of nodes and relations."""
        return [(), (key,)] if key.startswith("node:") else [()]

    def test_new_on_one_side_and_what_it_hangs_on_is_deleted_on_the_other(self) -> None:
        for (table, column), (key, row, _) in HANGS.items():
            for gone in self.ways(key):
                with self.subTest(table=table, column=column, line=bool(gone)):
                    one, two = self.side(drop(key), gone=gone), self.side(plus(table, row))
                    if table == "review" and gone:  # it stays with the deletion, for a restore, and is told
                        found = self.answered(one, two, {})
                        self.assertEqual((self.shows(found, table, row), [name for name in found.left if "review 2" in name] != []), (False, True))
                        continue
                    self.assertEqual(join([self.side()], one, two, {}).open.keys(), {key})
                    found = self.answered(one, two, {key: "ours"})
                    self.assertEqual((self.has(found, key), self.shows(found, table, row)), (False, False))
                    self.assertTrue(found.left)
                    found = self.answered(one, two, {key: "theirs"})
                    self.assertEqual((self.has(found, key), self.shows(found, table, row), found.left), (True, True, []))

    def test_changed_on_one_side_and_what_it_hangs_on_is_deleted_on_the_other(self) -> None:
        """A question about each. Every pair of answers is taken and has its effect."""
        for (table, column), (key, row, changing) in HANGS.items():
            if changing is None:
                continue
            for gone in self.ways(key):
                with mock.patch.object(self, "base", {**MORE, table: [*MORE.get(table, []), row]}):
                    one, two = self.side(drop(key), drop_row(table, row), gone=gone), self.side(change(table, row, *changing))
                    changed, own = {**row, changing[0]: changing[1]}, key_of_row(table, row)
                    first = join([self.side()], one, two, {}).open.keys()
                    self.assertEqual(first, {key, own} if gone else {own}, (table, column, gone))
                    for sides in product(("ours", "theirs"), repeat=len({key, own})):
                        wanted = dict(zip(dict.fromkeys((key, own)), sides, strict=True))
                        with self.subTest(table=table, column=column, line=bool(gone), wanted=wanted):
                            found, chosen = self.asked_until_done(one, two, wanted)
                            self.assertEqual(chosen.keys(), first if wanted[own] == "ours" else {key, own})
                            self.assertEqual(self.has(found, key), chosen.get(key) == "theirs")
                            self.assertEqual(self.shows(found, table, changed), set(sides) == {"theirs"})
                            if chosen.get(own) == "theirs" and chosen[key] == "ours":
                                self.assertTrue(found.left, "the answer to keep it has no effect, and nobody is told")

    def test_what_names_a_row_that_both_changed_stays_and_what_belongs_to_it_follows(self) -> None:
        """An own row that only names it is of no side. The evidence is a part of it."""
        for (table, column), (key, row, _) in HANGS.items():
            if key != F:
                continue
            for side, wrote in product(("ours", "theirs"), repeat=2):
                with self.subTest(table=table, column=column, side=side, wrote=wrote):
                    more = {"ours": [], "theirs": [], wrote: [plus(table, row)]}
                    found = self.answered(self.side(says(F, "one"), *more["ours"]), self.side(says(F, "two"), *more["theirs"]), {F: side})
                    self.assertEqual(self.said(found)["f"], {"ours": "one", "theirs": "two"}[side])
                    follows = table == "evidence" and side != wrote
                    self.assertEqual((self.shows(found, table, row), bool(found.left)), (not follows, follows))

    def test_a_relation_between_two_rows_that_are_deleted(self) -> None:
        """One comes back and the other does not: each answer holds, though the relation cannot be there."""
        ends = ("node:fn.x", "node:fn.y")
        with mock.patch.object(self, "base", {**MORE, "node": [*MORE["node"], *(node(end) for end in ends)]}):
            for gone in ((), ends, ends[:1]):
                one, two = self.side(*(drop(end) for end in ends), gone=gone), self.side(plus("edge", edge(*ends)))
                for sides in product(("ours", "theirs"), repeat=2):
                    with self.subTest(gone=gone, sides=sides):
                        found, chosen = self.asked_until_done(one, two, dict(zip(ends, sides, strict=True)))
                        self.assertEqual(chosen.keys(), set(ends[:1] if len(gone) == 1 and sides[0] == "ours" else ends))
                        self.assertEqual([self.has(found, end) for end in ends], [chosen.get(end) == "theirs" for end in ends])
                        self.assertEqual(self.shows(found, "edge", edge(*ends)), sides == ("theirs", "theirs"))

    def test_a_new_word_for_a_row_that_is_deleted(self) -> None:
        """The words of its own hang on a row, though no column names it."""
        words = f"{OWN_WORDS}{F[5:]}"
        one = self.side(drop(F), gone=(F,))
        two = self.side(plus("concept", {"key": words, "phrase": "f", **FREE}), plus("term", {"term": "money", "concept": words, "origin": "agent", **WORDS}))
        self.assertEqual({part.what for part in join([self.side()], one, two, {}).open[F]}, {f"concept:{words}, which names it", f"term:money|{words}, which names it"})
        for side in ("ours", "theirs"):
            self.assertEqual(self.shows(self.answered(one, two, {F: side}), "term", {"term": "money", "concept": words}), side == "theirs")

    def test_a_row_that_both_made_and_one_deleted(self) -> None:
        new = "node:fn.new"
        one, two = self.side(gone=(new,)), self.side(plus("node", node(new)))
        self.assertEqual([(part.what, part.ours) for part in join([self.side()], one, two, {}).open[new]], [("node", None)])
        self.assertFalse(self.has(self.answered(one, two, {new: "ours"}), new))
        self.assertTrue(self.has(self.answered(one, two, {new: "theirs"}), new))

    def test_what_nobody_changed_is_no_question(self) -> None:
        for gone in ((), (F,)):
            self.assertEqual(self.answered(self.side(drop(F), gone=gone), self.side(says(H, "two")), {}).left, [])


class TakenWhole(Case):
    """Both sides have the row, and a side is chosen for it."""

    base = {**MORE, "review": []}

    def passed(self, text: str, path: str, reason: str, round_: int = 1, verdict: str = "pass") -> dict[str, Any]:
        sha = compute_row_sha256("node", node(F, text), [proof(F, 1, path)])
        return {**review(F, reason, round_), "verdict": verdict, "row_sha256": sha}

    def rewrites(self, text: str, path: str) -> tuple[Edit, Edit]:
        return says(F, text), test_row_merge.cites(F, path)

    def reviews(self, joined: Joined) -> list[tuple[int, str]]:
        return [(row["round"], row["reason"]) for row in self.rows(joined, "review")]

    def decides(self, joined: Joined) -> str:
        """The review that counts for the row as it is joined."""
        row = next(row for row in self.rows(joined, "node") if row["id"] == F[5:])
        sha = compute_row_sha256("node", row, [row for row in self.rows(joined, "evidence") if row["row_key"] == F])
        last = deciding(self.rows(joined, "review"), sha)
        assert last is not None
        return str(last["reason"]) if last["row_sha256"] == sha else "of another text"

    def test_the_evidence_of_the_other_text_goes_and_is_told(self) -> None:
        one, two = self.side(says(F, "one"), plus("evidence", proof(F, 2, "b.py"))), self.side(says(F, "two"))
        (first, second) = join([self.side()], one, two, {}).open[F]
        self.assertEqual((first.what, second.what, second.theirs), ("node", "evidence 2", None))
        found = self.answered(one, two, {F: "theirs"})
        self.assertEqual([seq for key, seq in self.proofs(found) if key == "f"], [1])
        self.assertEqual(found.left, [f"evidence 2 of {F}, which ours wrote"])
        found = self.answered(one, two, {F: "ours"})
        self.assertEqual(([seq for key, seq in self.proofs(found) if key == "f"], found.left), ([1, 2], []))

    def test_the_text_comes_along_where_only_the_evidence_was_in_question(self) -> None:
        one, two = self.side(*self.rewrites("one", "b.py")), self.side(test_row_merge.cites(F, "c.py"))
        self.assertEqual([part.what for part in join([self.side()], one, two, {}).open[F]], ["evidence 1", "node"])
        for side, text, path in (("ours", "one", "b.py"), ("theirs", "before", "c.py")):
            found = self.answered(one, two, {F: side})
            self.assertEqual((self.said(found)["f"], path in self.rows(found, "evidence")[0]["locator_json"]), (text, True))

    def test_the_review_of_the_text_that_was_taken_counts(self) -> None:
        """No review is lost, and that of the other text does not come behind it, however many there are."""
        for more in (1, 2, 3):
            one = self.side(*self.rewrites("one", "b.py"), plus("review", self.passed("one", "b.py", "of one")))
            two = self.side(*self.rewrites("two", "c.py"), plus("review", *(self.passed("two", "c.py", f"of two {n}", n) for n in range(1, more + 1))))
            for side, last in (("ours", "of one"), ("theirs", f"of two {more}")):
                with self.subTest(more=more, side=side):
                    found = self.both_ways(one, two, f=side)
                    self.assertEqual((self.decides(found), len(self.reviews(found))), (last, more + 1))
                    self.assertEqual([round_ for round_, _ in self.reviews(found)], list(range(1, more + 2)))

    def test_a_review_of_the_same_text_keeps_its_place(self) -> None:
        """The other side refuted what is taken, before it wrote another text: that stands."""
        one = self.side(*self.rewrites("one", "b.py"), plus("review", self.passed("one", "b.py", "fine")))
        two = self.side(*self.rewrites("two", "c.py"), plus("review", self.passed("one", "b.py", "wrong", 2, "refuted"), self.passed("two", "c.py", "new", 3)))
        self.assertEqual(self.decides(self.both_ways(one, two, f="ours")), "wrong")

    def test_the_time_and_who_wrote_it_are_of_the_text_that_was_taken(self) -> None:
        first, at, late, wrote, other = "2026-12-01T00:00:00Z", "2026-12-02T00:00:00Z", "2026-12-03T00:00:00Z", "." + "a" * 12, "." + "b" * 12
        sides = {}
        for name, text, path, when, who in (("ours", "one", "b.py", at, wrote), ("theirs", "two", "c.py", late, other)):
            side = self.side(*self.rewrites(text, path), plus("evidence", proof(F, 2, f"{name}.py")), times=((F, when),))
            line = {**side.lines[TIME][0], "created_at": first}
            sides[name] = test_row_merge.replace(side, lines={**side.lines, TIME: [{**line, "said": line["said"] + who}]})
        for name, when, who in (("ours", at, wrote), ("theirs", late, other)):
            (line,) = self.answered(sides["ours"], sides["theirs"], {F: name}).lines[TIME]
            self.assertEqual((line["updated_at"], line["said"].endswith(who)), (when, True))


if __name__ == "__main__":
    unittest.main()
