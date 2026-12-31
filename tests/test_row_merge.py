"""Three states of the rows are joined: every case by itself, without git and without a file. `test_merge_row_by_row.py` has the command."""

from __future__ import annotations

import unittest
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import tests  # noqa: F401 - settings of its own
from gungye_wiki.domain.model import DumpState, Rows
from gungye_wiki.domain.removal import Deletions
from gungye_wiki.domain.row_merge import GONE, NOTE, TIME, Joined, Side, differences, join, side_of, unknown_answers
from gungye_wiki.domain.row_time import said_by
from gungye_wiki.domain.stored_tables import numbers_for

F, G, H = "node:fn.f", "node:fn.g", "node:fn.h"
Tables = dict[str, list[dict[str, Any]]]
Edit = Callable[[Tables], None]


def node(key: str, summary: str = "before") -> dict[str, Any]:
    return {"id": key[5:], "type": "function", "label": key[-1], "summary": summary, "attrs_json": "{}", "origin": "extract", "confidence": "heuristic"}


def proof(key: str, seq: int = 1, path: str = "a.py", line: int = 1) -> dict[str, Any]:
    return {"row_key": key, "seq": seq, "kind": "code", "source": "s", "locator_json": f'{{"line":{line},"path":"{path}"}}',
            "anchor_json": '{"sha256":"%s"}' % (path.encode().hex().ljust(64, "0"))}


def review(key: str, reason: str, round_: int = 1) -> dict[str, Any]:
    return {"row_key": key, "round": round_, "verdict": "unresolved", "row_sha256": "0" * 64, "reason": reason, "reviewer_checklist_version": "t",
            "reviewed_at": "2026-12-01T00:00:00+00:00"}


def edge(src: str, dst: str) -> dict[str, Any]:
    return {"src": src[5:], "rel": "calls", "dst": dst[5:], "origin": "extract", "confidence": "heuristic"}


def step(at: str) -> dict[str, Any]:
    return {"version": "1", "pack": "p", "applied_at": at, "sha256": "0" * 64}


def says(key: str, summary: str) -> Edit:
    return lambda t: t.update(node=[{**row, "summary": summary} if row["id"] == key[5:] else row for row in t["node"]])


def cites(key: str, path: str, line: int = 1) -> Edit:
    return lambda t: t.update(evidence=[proof(key, 1, path, line) if row["row_key"] == key and row["seq"] == 1 else row for row in t["evidence"]])


def plus(table: str, *rows: dict[str, Any]) -> Edit:
    return lambda t: t[table].extend(rows)


def without(key: str) -> Edit:
    def edit(t: Tables) -> None:
        t["node"] = [row for row in t["node"] if row["id"] != key[5:]]
        t["edge"] = [row for row in t["edge"] if key[5:] not in (row["src"], row["dst"])]
        for table in ("evidence", "review"):
            t[table] = [row for row in t[table] if row["row_key"] != key]
    return edit


def deletion(key: str) -> dict[str, Any]:
    empty = dict.fromkeys(("restored_at", "moved_at", "purged_at", "created_at", "updated_at", "moves", "content"))
    return {"row_key": key, "n": 1, "deleted_at": "2026-12-01T00:00:00Z", "reason": "gone", **empty}


BASE: Tables = {
    "source": [{"name": "s", "kind": "code", "location": "l", "main_branch": "main", "settings_json": "{}"}],
    "node": [node(F), node(G), node(H)], "edge": [edge(F, G)], "evidence": [proof(F), proof(G), proof(H)], "review": [review(F, "before")],
}


class Case(unittest.TestCase):
    def side(self, *edits: Edit, gone: tuple[str, ...] = (), notes: dict[str, str] | None = None, times: tuple[tuple[str, str], ...] = (), form: str = "sqldump-4") -> Side:
        first = Rows(BASE)
        tables = first.to_dict()
        for edit in edits:
            edit(tables)
        rows = Rows(tables)
        uids = numbers_for(rows, numbers_for(first, {}))
        lines = {key: [{"row_key": key, "created_at": "2026-12-01T00:00:00Z", "updated_at": at, "said": said_by(
            "node", next(row for row in rows.table("node") if row["id"] == key[5:]), [row for row in rows.table("evidence") if row["row_key"] == key])}]
            for key, at in times}
        return side_of(DumpState(rows, "", [], lines, notes or {}, Deletions([deletion(key) for key in gone]), uids=uids), form)

    def join(self, ours: Side, theirs: Side, *bases: Side, **chosen: str) -> Joined:
        return join(bases or [self.side()], ours, theirs, {f"node:fn.{name}": side for name, side in chosen.items()})

    def both_ways(self, one: Side, two: Side, **chosen: str) -> Joined:
        """Nothing is open, and it does not matter who merges whom."""
        turned = {"ours": "theirs", "theirs": "ours"}
        found, other = self.join(one, two, **chosen), self.join(two, one, **{key: turned[side] for key, side in chosen.items()})
        self.assertEqual((found.open, other.open), ({}, {}))
        self.assertEqual(found.rows, other.rows)
        return found

    def rows(self, joined: Joined, table: str) -> list[dict[str, Any]]:
        return [row for row, _ in joined.rows[table]]

    def said(self, joined: Joined) -> dict[str, str]:
        return {row["id"][-1]: row["summary"] for row in self.rows(joined, "node")}

    def proofs(self, joined: Joined) -> list[tuple[str, int]]:
        return [(row["row_key"][-1], row["seq"]) for row in self.rows(joined, "evidence")]


class Decided(Case):
    def test_the_values_of_a_relation_come_with_the_side_that_wrote_them(self) -> None:
        def says(t: Tables) -> None:
            t["edge"] = [{**row, "attrs_json": '{"state":"open"}'} for row in t["edge"]]

        ours, theirs = self.side(says, form="sqldump-5"), self.side(form="sqldump-5")
        (row,) = self.rows(self.both_ways(ours, theirs), "edge")
        self.assertEqual(row["attrs_json"], '{"state":"open"}')
        two = self.join(ours, self.side(lambda t: t.update(edge=[{**row, "attrs_json": '{"state":"done"}'} for row in t["edge"]]), form="sqldump-5"))
        self.assertEqual([part.differing() for parts in two.open.values() for part in parts], [["attrs_json"]])

    def test_changed_on_one_side_or_alike_on_both(self) -> None:
        found = self.both_ways(self.side(says(F, "one"), says(H, "alike")), self.side(says(G, "two"), says(H, "alike")))
        self.assertEqual(self.said(found), {"f": "one", "g": "two", "h": "alike"})
        base = self.side()
        self.assertEqual({row["id"]: uid for row, uid in found.rows["node"]}, {row["id"]: uid for row, uid in base.rows["node"].values()})

    def test_new_rows_of_both(self) -> None:
        new = [f"node:fn.{name}" for name in "xyz"]
        found = self.both_ways(self.side(plus("node", node(new[0]), node(new[2])), plus("evidence", proof(new[0]))),
                               self.side(plus("node", node(new[1]), node(new[2])), plus("evidence", proof(new[1]))))
        self.assertEqual("".join(self.said(found)), "fghxyz")
        self.assertEqual(self.proofs(found), [(name, 1) for name in "fghxy"])

    def test_deleted_on_one_side_and_unchanged_on_the_other(self) -> None:
        found = self.both_ways(self.side(without(F)), self.side(says(G, "two")))
        self.assertEqual((self.said(found), self.proofs(found)), ({"g": "two", "h": "before"}, [("g", 1), ("h", 1)]))
        self.assertEqual((found.rows["edge"], found.rows["review"]), ([], []))

    def test_only_the_place_of_a_cited_text_moved_on_the_other_side(self) -> None:
        self.assertEqual("".join(self.said(self.both_ways(self.side(without(F)), self.side(cites(F, "a.py", 7))))), "gh")

    def test_evidence_and_reviews_that_both_added(self) -> None:
        found = self.both_ways(self.side(plus("evidence", proof(F, 2, "b.py")), plus("review", review(F, "one", 2))),
                               self.side(plus("evidence", proof(F, 2, "c.py")), plus("review", review(F, "two", 2))))
        self.assertEqual([seq for key, seq in self.proofs(found) if key == "f"], [1, 2, 3])
        self.assertEqual({row["round"] for row in self.rows(found, "review")}, {1, 2, 3})
        self.assertEqual({row["reason"] for row in self.rows(found, "review")}, {"before", "one", "two"})

    def test_one_step_of_the_pack_that_both_took(self) -> None:
        found = self.both_ways(self.side(plus("schema_migration", step("2026-12-02"))), self.side(plus("schema_migration", step("2026-12-01"))))
        self.assertEqual([row["applied_at"] for row in self.rows(found, "schema_migration")], ["2026-12-01"])

    def test_what_is_noted_beside_the_rows(self) -> None:
        base = self.side(notes={"a": "2026-12-01T00:00:00Z", "b": "2026-12-01T00:00:00Z"})
        found = self.join(self.side(notes={"a": "2026-12-01T00:00:00Z"}), self.side(notes={**{x: "2026-12-01T00:00:00Z" for x in "abc"}}), base)
        self.assertEqual([line["subject"] for line in found.lines[NOTE]], ["a", "c"])

    def test_a_row_has_the_time_of_what_it_says(self) -> None:
        first, one, two = ("2026-12-0%dT00:00:00Z" % day for day in (1, 2, 3))
        found = self.both_ways(self.side(says(F, "one"), times=((F, one), (G, first), (H, first))),
                               self.side(says(G, "two"), without(H), times=((F, first), (G, two))))
        self.assertEqual({line["row_key"]: line["updated_at"] for line in found.lines[TIME]}, {F: one, G: two})

    def with_lines(self, side: Side, *lines: tuple[str, str | None, str | None, str]) -> Side:
        """The side with these lines of times: key, two times, and what stands behind the content."""
        said = [{"row_key": key, "created_at": first, "updated_at": last, "said": said_by("node", node(key), [proof(key)]) + who if who else None}
                for key, first, last, who in lines]
        return replace(side, lines={**side.lines, TIME: said})

    def test_a_row_keeps_who_wrote_and_who_reviewed_it(self) -> None:
        at, wrote, both = "2026-12-01T00:00:00Z", "." + "a" * 12, "." + "a" * 12 + "." + "b" * 12
        found = self.both_ways(self.with_lines(self.side(), (F, at, at, both), (G, at, at, wrote)), self.with_lines(self.side(), (F, at, at, wrote), (G, at, at, wrote)))
        self.assertEqual({line["row_key"]: line["said"][16:] for line in found.lines[TIME]}, {F: both, G: wrote})

    def test_passages_keep_their_days(self) -> None:
        first, last = "2026-12-01T00:00:00Z", "2026-12-02T00:00:00Z"
        here = plus("chunk", {"chunk_id": "c1", "source": "s", "locator_json": '{"doc_id":"a.md"}', "parent_id": None, "text": "one", "anchor_json": "{}"})
        days = {"passages:s|a.md": (first, None), "gone:s|b.md": (first, last)}
        side = self.with_lines(self.side(here), *((key, *times, "") for key, times in days.items()))
        found = self.both_ways(side, side)
        self.assertEqual({line["row_key"]: (line["created_at"], line["updated_at"]) for line in found.lines[TIME]}, days)

    def test_the_text_of_a_passage_is_no_difference_where_the_files_have_none(self) -> None:
        def passage(text: str) -> Edit:
            return plus("chunk", {"chunk_id": "c", "source": "s", "locator_json": "{}", "anchor_json": "{}", "parent_id": None, "text": text})

        self.assertEqual(self.join(self.side(passage("one")), self.side(passage("two"))).open.keys(), {"chunk:c"})
        found = self.both_ways(self.side(passage("one"), form="sqldump-5"), self.side(passage("two"), form="sqldump-5"))
        self.assertIsNone(self.rows(found, "chunk")[0]["text"])


class Open(Case):
    def test_changed_differently(self) -> None:
        ours, theirs = self.side(says(F, "one")), self.side(says(F, "two"))
        (part,) = self.join(ours, theirs).open[F]
        self.assertEqual((part.what, part.differing(), part.ours["summary"], part.theirs["summary"]), ("node", ["summary"], "one", "two"))
        for side, said in (("ours", "one"), ("theirs", "two")):
            self.assertEqual(self.said(self.both_ways(ours, theirs, f=side))["f"], said)

    def test_evidence_of_one_row_that_both_changed(self) -> None:
        ours, theirs = self.side(cites(F, "b.py")), self.side(cites(F, "c.py"))
        self.assertEqual([part.what for part in self.join(ours, theirs).open[F]], ["evidence 1"])
        found = self.both_ways(ours, theirs, f="theirs")
        self.assertIn("c.py", self.rows(found, "evidence")[0]["locator_json"])

    def test_deleted_here_and_changed_there(self) -> None:
        ours, theirs = self.side(without(F)), self.side(says(F, "two"), plus("evidence", proof(F, 2, "b.py")))
        self.assertEqual([part.ours for part in self.join(ours, theirs).open[F]], [None, None])
        found = self.both_ways(ours, theirs, f="ours")
        self.assertEqual(("".join(self.said(found)), self.proofs(found), found.rows["edge"]), ("gh", [("g", 1), ("h", 1)], []))
        found = self.both_ways(ours, theirs, f="theirs")
        self.assertEqual((self.said(found)["f"], self.proofs(found)[:2], len(found.rows["edge"]), len(found.rows["review"])), ("two", [("f", 1), ("f", 2)], 1, 1))

    def test_deleted_here_and_named_by_something_new_there(self) -> None:
        call = edge(H, G)
        ours, theirs = self.side(without(G)), self.side(plus("edge", call), plus("evidence", proof("edge:fn.h|calls|fn.g")))
        self.assertEqual([part.what for part in self.join(ours, theirs).open[G]], ["edge:fn.h|calls|fn.g, which names it"])
        found = self.both_ways(ours, theirs, g="ours")
        self.assertEqual(("".join(self.said(found)), found.rows["edge"], len(found.rows["evidence"])), ("fh", [], 2))
        found = self.both_ways(ours, theirs, g="theirs")
        self.assertEqual(("".join(self.said(found)), len(found.rows["edge"]), len(found.rows["evidence"])), ("fgh", 2, 4))

    def test_what_comes_back_does_not_bring_a_relation_to_a_row_that_stays_deleted(self) -> None:
        found = self.both_ways(self.side(without(F), without(G)), self.side(says(F, "two")), f="theirs")
        self.assertEqual(("".join(self.said(found)), found.rows["edge"]), ("fh", []))

    def test_a_deletion_that_a_line_tells_of(self) -> None:
        ours, theirs = self.side(without(F), gone=(F,)), self.side(says(F, "two"))
        self.assertEqual(self.join(ours, theirs).open.keys(), {F})
        self.assertEqual(list(differences(theirs, self.both_ways(ours, theirs, f="ours")))[0], ("node", 2, 0, 0, 1))
        found = self.both_ways(ours, theirs, f="ours")  # the changed row lies beside the deletion, which takes it in
        self.assertEqual((self.said(found)["f"], len(found.lines[GONE])), ("two", 1))
        found = self.both_ways(ours, theirs, f="theirs")
        self.assertEqual((self.said(found)["f"], found.lines[GONE], len(found.rows["edge"])), ("two", [], 1))

    def test_a_review_beside_a_deletion_that_a_line_tells_of_is_kept_for_a_restore(self) -> None:
        found = self.both_ways(self.side(without(F), gone=(F,)), self.side(plus("review", review(F, "two", 2))))
        self.assertIn("two", [row["reason"] for row in self.rows(found, "review")])

    def test_where_two_common_commits_disagree(self) -> None:
        ours, theirs = self.side(says(F, "one")), self.side(says(F, "two"))
        self.assertEqual(self.join(ours, theirs, ours, theirs).open.keys(), {F})
        self.assertEqual(self.said(self.join(ours, theirs, ours, ours))["f"], "two")

    def test_an_answer_to_no_question(self) -> None:
        found = self.join(self.side(says(F, "one")), self.side(says(F, "two")), f="ours", g="ours")
        self.assertEqual((found.open, unknown_answers(found, {F: "ours", G: "ours"})), ({}, [G]))


if __name__ == "__main__":
    unittest.main()
