"""Deletion and restore on rows alone: what goes, what holds after a merge, what comes back."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.domain.model import TABLE_ORDER, Rows  # noqa: E402
from gungye_wiki.domain.removal import DELETED, LIVE, PURGED, Content, Deletions, Move, RestoreError, in_order, take_out  # noqa: E402
from gungye_wiki.domain.row_hash import row_key_for_row  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
AUTHOR = {"origin": "agent", "confidence": "confirmed"}


def node(name: str, text: str = "", kind: str = "module", **attrs: str) -> dict[str, Any]:
    if kind == "module":
        attrs.setdefault("path", f"{name}.py")
    return {"id": name, "type": kind, "label": name, "summary": text or f"text of {name}", "attrs_json": json.dumps(attrs), **AUTHOR}


def edge(ends: str, rel: str = "imports") -> dict[str, Any]:
    src, dst = ends.split(">")
    return {"src": src, "rel": rel, "dst": dst, **AUTHOR}


def key_of(ends: str, rel: str = "imports") -> str:
    return row_key_for_row("edge", edge(ends, rel))


def proof(key: str, seq: int = 1, source: str = "s") -> dict[str, Any]:
    return {"row_key": key, "seq": seq, "kind": "doc", "source": source,
            "locator_json": json.dumps({"doc_id": "a.md", "section": "", "paragraph": seq}), "anchor_json": json.dumps({"sha256": f"{seq:064d}"})}


def verdict(key: str, number: int, said: str = "pass") -> dict[str, Any]:
    return {"row_key": key, "round": number, "verdict": said, "row_sha256": "0" * 64, "reason": "",
            "reviewer_checklist_version": "1", "reviewed_at": "2026-01-01T00:00:00Z"}


def gap(name: str, start: str, state: str = "open", by: str = "") -> dict[str, Any]:
    attrs = {"kind": "import", "reason": "ambiguous", "rel": "imports", "from": start, "waits": 1, "tool": "t", "state": state}
    return {**node(name, kind="gap"), "attrs_json": json.dumps({**attrs, **({"filled_by": by} if by else {})})}


def rows_of(nodes: str = "a m x z", edges: str = "", **more: list[dict[str, Any]]) -> Rows:
    tables: dict[str, list[dict[str, Any]]] = {
        "source": [{"name": "s", "kind": "doc", "location": ".", "main_branch": "", "settings_json": "{}"}],
        "node": [node(n) for n in nodes.split()], "edge": [edge(e) for e in edges.split()]}
    for table, items in more.items():
        tables.setdefault(table, []).extend(items)
    return Rows(tables)


def same(rows: Rows, _: Any) -> Rows:
    return rows


def ids(rows: Rows) -> str:
    return " ".join(r["id"] for r in rows.table("node"))


def ends(rows: Rows) -> str:
    return " ".join(f"{r['src']}>{r['dst']}" for r in rows.table("edge"))


def bare(rows: Rows) -> dict[str, list[dict[str, Any]]]:
    return {t: [{k: v for k, v in r.items() if k != "confidence"} for r in rows.table(t)] for t in TABLE_ORDER}


class KB:
    """The live rows and the deletion lines of one branch; `with_` joins lines as git does, `rows` are given by the test."""

    def __init__(self, rows: Rows, deleted: Deletions | None = None) -> None:
        self.rows, self.deleted = rows, deleted or Deletions([])
        self.behind: dict[str, str] = {}

    def branch(self) -> KB:
        return KB(self.rows, self.deleted)

    def delete(self, *keys: str, now: str = "2026-03", **more: Any) -> KB:
        self.rows, self.deleted = self.deleted.delete(self.rows, keys, now, "why", **more)
        return self

    def restore(self, *keys: str, now: str = "2026-06", upgrade: Any = same) -> KB:
        done = self.deleted.restore(self.rows, keys, now, PACK, upgrade, lambda rows: faults_of(rows, PACK))
        self.rows, self.deleted, self.behind, self.times, self.came = done.rows, done.deletions, done.behind, done.times, done.came
        return self

    def write(self, now: str = "2026-05") -> KB:
        self.rows, self.beside = take_out(self.rows, self.deleted.keys())
        self.deleted = self.deleted.move_in(self.beside, now)
        return self

    def with_(self, other: KB, rows: Rows, moves: tuple[Move, ...] = ()) -> KB:
        return KB(rows, Deletions([*self.deleted.lines(), *other.deleted.lines()], (*self.deleted.moves, *other.deleted.moves, *moves)))

    def shown(self) -> Rows:
        return take_out(self.rows, self.deleted.keys())[0]


class RemovalTest(unittest.TestCase):
    def refused(self, kb: KB, said: str, *keys: str) -> None:
        before = bare(kb.rows), kb.deleted.lines()
        with self.assertRaises(RestoreError) as caught:
            kb.restore(*keys)
        self.assertIn(said, str(caught.exception))
        self.assertEqual((bare(kb.rows), kb.deleted.lines()), before)

    def everything(self) -> Rows:
        e, r = key_of("a>x"), "node:x"
        concept = {"confidence": "confirmed"}
        return rows_of(
            edges="a>x x>m a>m",
            node=[gap("gap.1", "a", "filled", e), gap("gap.2", "x")],
            concept=[{"key": "say.x", "phrase": "x", **concept}, {"key": "money", "phrase": "m", **concept}],
            concept_rel=[{"src": "say.x", "rel": "isA", "dst": "money", "evidence": "", **concept}],
            term=[{"term": "cash", "concept": "say.x", "origin": "agent", "evidence": "", **concept},
                  {"term": "coin", "concept": "money", "origin": "agent", "evidence": "", **concept}],
            node_concept=[{"node_id": "x", "concept": "money", "evidence": "", **concept},
                          {"node_id": "m", "concept": "say.x", "evidence": "", **concept},
                          {"node_id": "m", "concept": "money", "evidence": "", **concept}],
            chunk=[{"chunk_id": "c1", "source": "s", "locator_json": "{}", "anchor_json": "{}", "parent_id": None, "text": "t"}],
            chunk_node=[{"chunk_id": "c1", "node_id": "x", "origin": "agent", **concept}, {"chunk_id": "c1", "node_id": "m", "origin": "agent", **concept}],
            evidence=[proof(e), proof(r), proof(r, 2), proof("term:cash|say.x"), proof(key_of("a>m"))],
            review=[verdict(e, 1), verdict(r, 1, "refuted"), verdict(r, 2), verdict("node:m", 1)])

    def test_all_that_hangs_on_a_node_goes_with_it_and_comes_back(self) -> None:
        kb = KB(self.everything())
        before = bare(kb.rows)
        self.assertEqual(faults_of(kb.rows, PACK), [])
        kb.delete("node:x")
        self.assertEqual(faults_of(kb.rows, PACK), [])
        self.assertEqual((ids(kb.rows), ends(kb.rows)), ("a gap.1 m z", "a>m"))
        self.assertEqual([len(kb.rows.table(t)) for t in ("concept", "concept_rel", "term", "node_concept", "chunk_node", "chunk", "evidence", "review")],
                         [1, 0, 1, 1, 1, 1, 1, 1])
        self.assertEqual(json.loads(kb.rows.by_key("node")[("gap.1",)]["attrs_json"])["state"], "open")
        kb.restore("node:x")
        passed = [v for v in before["review"] if v["verdict"] == "pass" and v["row_key"] != "node:m"]
        before["review"] = [v for v in before["review"] if v not in passed]
        self.assertEqual((bare(kb.rows), kb.behind, len(passed)), (before, {}, 2))
        self.assertTrue(all(json.dumps(v["row_key"]) in kb.deleted.lines()[0]["content"] for v in passed))  # they stay in the line
        for key in kb.came:
            table = key.split(":")[0]
            self.assertEqual({r["confidence"] for r in kb.rows.table(table) if row_key_for_row(table, r) == key}, {"heuristic"})

    def test_only_existing_nodes_relations_and_terms_are_deleted(self) -> None:
        kb = KB(self.everything())
        for key, said in (("concept:say.x", "only a node, relation or term"), ("node:nobody", "row not found"), ("node:gap.1", "a gap of the map")):
            with self.subTest(key), self.assertRaisesRegex(ValueError, said):
                kb.delete(key)
        with self.assertRaisesRegex(ValueError, "deleted already"):
            kb.delete("node:x").delete("node:x")

    def test_a_tool_that_takes_the_row_away_does_not_undo_the_deletion(self) -> None:  # r1
        base = KB(rows_of())
        a, b = base.branch().delete("node:x"), KB(rows_of("a m z"))
        for one, other in ((a, b), (b, a)):
            kb = one.with_(other, rows_of("a m z")).write()
            self.assertEqual(kb.deleted.status("node:x"), DELETED)
            kb.rows = rows_of("a m x z")  # the tool draws it again
            self.assertEqual((ids(kb.shown()), ids(kb.write().rows)), ("a m z", "a m z"))

    def test_a_deletion_follows_an_id_that_moved_on_the_other_branch(self) -> None:  # r2
        a = KB(rows_of()).delete("node:x")
        kb = a.with_(KB(rows_of()), rows_of("a c2 m z", "a>c2"), (Move("m1", {"x": "c2"}),))
        self.assertEqual((ids(kb.shown()), ends(kb.shown())), ("a m z", ""))
        self.assertEqual((ids(kb.write().rows), kb.deleted.status("node:c2"), kb.deleted.status("node:x")), ("a m z", DELETED, LIVE))
        self.refused(kb, "node:x is node:c2 now", "node:x")
        kb.restore("node:c2")
        self.assertEqual((ids(kb.rows), ends(kb.rows)), ("a c2 m z", "a>c2"))

    def test_what_a_line_holds_moves_with_the_ids(self) -> None:
        rows = self.everything()
        deleted = KB(rows).delete("node:x").deleted
        moved = Move("m1", {"x": "c2", "a": "b", "gap.1": "gap.9", "gap.2": "gap.8"})
        live = KB(rows_of("b m z", "b>m", node=[gap("gap.9", "b", "open", key_of("b>c2"))], concept=[{"key": "money", "phrase": "m", "confidence": "confirmed"}],
                          chunk=rows.table("chunk")), Deletions(deleted.lines(), [moved]))
        live.restore("node:c2")
        self.assertEqual((live.behind, faults_of(live.rows, PACK)), ({}, []))
        self.assertEqual((ids(live.rows), ends(live.rows)), ("b c2 gap.8 gap.9 m z", "b>c2 b>m c2>m"))
        self.assertEqual([t["concept"] for t in live.rows.table("term")], ["say.c2"])
        self.assertEqual(json.loads(live.rows.by_key("node")[("gap.9",)]["attrs_json"])["state"], "filled")
        self.assertEqual(json.loads(live.rows.by_key("node")[("gap.8",)]["attrs_json"])["from"], "c2")

    def test_no_clock_decides(self) -> None:  # r3
        a = KB(rows_of()).delete("node:x", now="2027-02").restore("node:x", now="2027-03")
        b = KB(rows_of()).delete("node:x", now="2026-04")
        kb = a.with_(b, rows_of("a m z"))
        self.assertEqual((kb.deleted.status("node:x"), kb.deleted.lost(kb.rows)), (LIVE, ["node:x"]))
        settled = kb.branch().delete("node:x")
        self.assertEqual((settled.deleted.status("node:x"), settled.deleted.lost(settled.rows)), (DELETED, []))
        for one in (kb, settled):  # settled as deleted it can still come back
            self.assertEqual(ids(one.restore("node:x").rows), "a m x z")
            self.assertEqual((one.deleted.status("node:x"), one.deleted.lost(one.rows)), (LIVE, []))

    def test_two_cycles_against_one_deletion(self) -> None:  # T2
        a = KB(rows_of())
        for _ in range(2):
            a.delete("node:x").restore("node:x")
        kb = a.with_(KB(rows_of()).delete("node:x", now="2026-09"), rows_of("a m z"))
        self.assertEqual(kb.deleted.lost(kb.rows), ["node:x"])
        self.assertEqual((ids(kb.restore("node:x").rows), kb.deleted.top("node:x")), ("a m x z", 6))

    def test_a_reverted_restore_can_be_done_again(self) -> None:  # T3
        kb = KB(rows_of()).delete("node:x")
        self.assertEqual(ids(kb.branch().restore("node:x").rows), "a m x z")
        self.assertEqual(ids(kb.restore("node:x").rows), "a m x z")

    def test_a_relation_that_does_not_fit_any_more_stays(self) -> None:  # r8
        kb = KB(rows_of("a b c", "a>b")).delete(key_of("a>b"))
        kb.rows = rows_of("a c")
        self.refused(kb, "b is gone", key_of("a>b"))
        kb = KB(rows_of("a b c", "a>b c>a")).delete("node:a")
        kb.rows = rows_of("c")
        kb.restore("node:a")
        self.assertEqual((ids(kb.rows), ends(kb.rows), kb.behind), ("a c", "c>a", {key_of("a>b"): "b is gone"}))

    def test_what_is_drawn_on_a_deleted_node_is_taken_out(self) -> None:  # r8b
        kb = KB(rows_of("a b c", "c>a")).delete("node:a")
        rows, new = take_out(rows_of("b c", "c>a"), kb.deleted.keys())
        self.assertEqual((ends(rows), {k: c.keys() for k, c in new.items()}), ("", {"node:a": [key_of("c>a")]}))

    def test_a_gap_is_open_while_its_relation_is_away(self) -> None:  # r9
        key = key_of("a>b")
        def state(kb: KB) -> str:
            return json.loads(kb.rows.by_key("node")[("gap.1",)]["attrs_json"])["state"]

        kb = KB(rows_of("a b", "a>b", node=[gap("gap.1", "a", "filled", key)])).delete(key)
        self.assertEqual(state(kb), "open")
        for other in (rows_of("a b"), rows_of("a b c", "a>c", node=[gap("gap.1", "a", "filled", key_of("a>c"))])):
            self.refused(KB(other, kb.deleted), "the gap gap.1 is gone or filled otherwise", key)
        self.assertEqual((state(kb.restore(key)), ends(kb.rows)), ("filled", "a>b"))
        kb = KB(kb.rows).delete("node:b")  # the same relation, taken along
        kb.rows = rows_of("a")
        self.assertEqual((ids(kb.restore("node:b").rows), list(kb.behind)), ("a b", [key]))
        kb = KB(rows_of("a b", "a>b", node=[gap("gap.1", "a", "filled", key)])).delete("node:a")
        kb.rows = Rows({"source": kb.rows.table("source")})
        self.assertEqual((ids(kb.restore("node:a").rows), state(kb)), ("a gap.1", "open"))

    def test_a_purge_leaves_the_key_and_no_text(self) -> None:  # r10
        deleted = KB(rows_of()).delete("node:x")
        self.assertTrue(any("text of x" in str(rows) for _, rows in deleted.deleted.held()))
        a = KB(deleted.rows, deleted.deleted.purge(["node:x"], "2026-04"))
        self.assertEqual((a.deleted.status("node:x"), list(a.deleted.held()), len(a.deleted.lines())), (PURGED, [], 1))
        self.assertNotIn("text of x", str(a.deleted.lines()))
        self.refused(a, "was purged", "node:x")
        for one, other in ((a, deleted), (deleted, a)):
            kb = one.with_(other, a.rows)
            self.assertEqual((kb.deleted.status("node:x"), kb.deleted.unclean(), list(kb.deleted.held())), (PURGED, ["node:x"], []))
            self.assertEqual(kb.write().deleted.lines(), a.deleted.lines())
        with self.assertRaisesRegex(ValueError, "node:m: no deletion holds text of it"):
            a.deleted.purge(["node:m"], "2026-04")
        with self.assertRaisesRegex(ValueError, "node:x is purged already"):
            a.deleted.purge(["node:x"], "2026-04")

    def test_the_older_text_of_a_live_row_is_purged_and_the_row_stays(self) -> None:
        old = KB(rows_of()).delete("node:x", now="2026-02")
        a = old.branch().restore("node:x")
        a.rows = rows_of("a m z", node=[node("x", "the corrected words")])
        self.assertIn("1 older text(s)", a.deleted.rounds("node:x", a.rows.get("node", ("x",)))[0])
        a.deleted = a.deleted.purge(["node:x"], "2026-04")
        self.assertEqual((a.deleted.status("node:x"), a.deleted.lost(a.rows), list(a.deleted.held()), a.deleted.unclean()), (LIVE, [], [], []))
        self.assertNotIn("text of x", str(a.deleted.lines()))
        for one, other in ((a, old), (old, a)):  # an older branch brings the text back
            kb = one.with_(other, a.rows)
            self.assertEqual((kb.deleted.status("node:x"), kb.deleted.unclean(), list(kb.deleted.held())), (LIVE, ["node:x"], []))
            self.assertEqual((ids(kb.write().rows), kb.deleted.lines()), ("a m x z", a.deleted.lines()))
        self.assertEqual(ids(a.delete("node:x", now="2026-05").rows), "a m z")
        self.assertEqual(a.restore("node:x").rows.by_key("node")[("x",)]["summary"], "the corrected words")

    def test_a_purge_for_good_beats_one_of_the_older_text(self) -> None:
        old = KB(rows_of()).delete("node:x")
        good = KB(old.rows, old.deleted.purge(["node:x"], "2026-04"))
        a = old.branch().restore("node:x")
        a.deleted = a.deleted.purge(["node:x"], "2026-05")
        for one, other in ((a, good), (good, a)):
            kb = one.with_(other, rows_of())
            self.assertEqual((kb.deleted.status("node:x"), ids(kb.write().rows), kb.deleted.status("node:x")), (PURGED, "a m z", PURGED))

    def test_what_goes_in_ordinary_use_is_no_loss(self) -> None:
        key = key_of("a>x")
        for branches in (False, True):  # the relation came back; then its node is deleted, here or on another branch
            kb = KB(rows_of(edges="a>x")).delete(key).restore(key)
            if branches:
                kb = kb.with_(KB(rows_of(edges="a>x")).delete("node:x"), rows_of("a m z"))
            else:
                kb.delete("node:x")
            self.assertEqual(kb.deleted.lost(kb.rows), [])
            kb.restore("node:x")
            self.assertEqual((ends(kb.rows), kb.deleted.lost(kb.rows)), ("a>x", []))
        kb = KB(rows_of()).delete("node:x").restore("node:x")
        without = rows_of("a m z")
        kb.deleted = kb.deleted.gone_with(kb.rows, without, "2026-06")
        self.assertEqual((kb.deleted.lost(without), kb.deleted.status("node:x")), ([], LIVE))  # it may be drawn again
        one = KB(rows_of()).delete("node:x").restore("node:x")
        both = KB(without, kb.deleted).with_(one.delete("node:x").restore("node:x"), without)
        self.assertEqual(both.deleted.lost(without), ["node:x"])  # taken by a tool here, deleted and restored there
        again = kb.deleted.gone_with(rows_of(), without, "2026-07")
        self.assertEqual(again.lines(), kb.deleted.lines())  # said once

    def test_a_deletion_beats_a_tool_that_took_the_row(self) -> None:
        base, without = KB(rows_of()).delete("node:x").restore("node:x"), rows_of("a m z")
        tool = KB(without, base.deleted.gone_with(base.rows, without, "2026-07"))
        person = base.branch().delete("node:x")
        for one, other in ((tool, person), (person, tool)):
            kb = one.with_(other, rows_of())  # and the tool found it again
            self.assertEqual((kb.deleted.status("node:x"), ids(kb.shown()), kb.deleted.lost(without)), (DELETED, "a m z", []))
            self.assertEqual(ids(kb.write().restore("node:x").rows), "a m x z")

    def test_text_that_a_purge_had_taken_never_comes_back_quietly(self) -> None:
        old = KB(rows_of()).delete("node:x", now="2026-02")
        a = old.branch().restore("node:x", now="2026-04")
        a.rows = rows_of("a m z", node=[node("x", "clean")])
        a.deleted = a.deleted.purge(["node:x"], "2026-05")
        self.assertEqual(a.deleted.revived(a.rows), [])
        gone = a.branch().delete("node:x")
        self.assertEqual(gone.deleted.revived(gone.rows), [])  # a deletion that knows of the purge
        self.assertEqual(gone.restore("node:x").deleted.revived(gone.rows), [])
        there = old.branch().restore("node:x", now="2026-06")
        twice = there.branch().delete("node:x", now="2026-07")
        without = rows_of("a m z")
        for one, other, rows, state in (
            (a, twice, a.rows, DELETED),  # deleted again over there, and its row here is moved in
            (a, twice, without, DELETED),
            (a, twice.branch().restore("node:x"), a.rows, LIVE),
            (a, there, there.rows, LIVE),  # the old text is in the live row
            (a.branch().delete("node:x"), there, there.rows, DELETED),  # it stands beside the deletion and is moved in
        ):
            for x, y in ((one, other), (other, one)):
                kb = x.with_(y, rows).write()
                self.assertEqual((kb.deleted.status("node:x"), kb.deleted.revived(kb.rows)), (state, ["node:x"]))
                self.assertEqual(kb.write().deleted.revived(kb.rows), ["node:x"])  # until somebody settles it
                if state == DELETED:
                    good = KB(kb.rows, kb.deleted.purge(["node:x"], "2026-09"))
                    self.assertEqual((good.deleted.revived(good.rows), good.deleted.status("node:x")), ([], PURGED))
                    kb.restore("node:x")
                kb.deleted = kb.deleted.purge(["node:x"], "2026-09", kb.deleted.revived(kb.rows))
                self.assertEqual((kb.deleted.revived(kb.rows), kb.deleted.lost(kb.rows), list(kb.deleted.held())), ([], [], []))
        # Git may bring back the lines that the purge replaced; they tell nothing new.
        lines = old.branch().restore("node:x", now="2026-04")
        kb = a.with_(lines, a.rows)
        self.assertEqual((kb.deleted.unclean(), kb.deleted.revived(kb.rows), kb.write().deleted.unclean()), (["node:x"], [], []))

    def test_other_rounds_and_texts_are_said(self) -> None:
        base = KB(rows_of()).delete("node:x", now="2026-02")
        a = base.branch().restore("node:x", now="2026-03").delete("node:x", now="2026-04")
        b = base.branch().restore("node:x", now="2026-03-02")
        b.rows = rows_of("a m z", node=[node("x", "of b")])
        b.delete("node:x", now="2026-05")
        both = a.with_(b, rows_of("a m z"))
        said = " / ".join(both.deleted.rounds("node:x"))
        self.assertIn("the lines hold 2 texts of it; the last one is taken, of 2026-05", said)
        self.assertIn("two branches restored it independently of each other (round 2)", said)
        self.assertIn("two branches deleted it independently of each other (round 3)", said)
        self.assertEqual(base.deleted.rounds("node:x"), [])

    def test_a_purge_holds_against_a_restore_and_an_edit(self) -> None:  # T7
        deleted = KB(rows_of()).delete("node:x")
        a = KB(deleted.rows, deleted.deleted.purge(["node:x"], "2026-04"))
        b = deleted.branch().restore("node:x")
        kb = a.with_(b, rows_of(node=[node("y")]))
        self.assertEqual((kb.deleted.status("node:x"), ids(kb.shown()), kb.deleted.lost(kb.rows)), (PURGED, "a m y z", []))
        self.assertEqual((ids(kb.write().rows), list(kb.beside), len(kb.deleted.lines())), ("a m y z", ["node:x"], 1))
        self.assertNotIn("text of x", str(kb.deleted.lines()))
        self.assertEqual((kb.deleted.status("node:x"), kb.deleted.unclean()), (PURGED, []))  # also once the lines are settled
        b.rows = rows_of("a m z", node=[node("x", "newer words")])
        kb = a.with_(b.delete("node:x"), rows_of("a m z"))  # deleted anew over there, with a higher count
        self.assertEqual((list(kb.deleted.held()), kb.deleted.unclean()), ([], ["node:x"]))
        self.refused(kb, "was purged", "node:x")
        self.assertNotIn("newer words", str(kb.write().deleted.lines()))

    def test_both_delete_and_what_either_held_comes_back(self) -> None:  # r11
        a = KB(rows_of()).delete("node:x", now="2026-03")
        b = KB(rows_of(edges="a>x")).delete("node:x", now="2026-02")
        for one, other in ((a, b), (b, a)):
            kb = one.with_(other, rows_of("a m z"))
            self.assertEqual((kb.deleted.status("node:x"), kb.deleted.top("node:x")), (DELETED, 1))
            self.assertEqual((ids(kb.restore("node:x").rows), ends(kb.rows)), ("a m x z", "a>x"))

    def test_a_relation_the_other_branch_added_is_kept_with_the_node(self) -> None:  # T1
        a = KB(rows_of()).delete("node:x")
        kb = a.with_(KB(rows_of()), rows_of("a m z", "a>x", evidence=[proof(key_of("a>x"))]))
        self.assertEqual((ends(kb.shown()), faults_of(kb.shown(), PACK)), ("", []))
        self.assertEqual((ends(kb.write().rows), len(kb.deleted.lines()), kb.write().beside), ("", 2, {}))
        self.assertEqual((ends(kb.restore("node:x").rows), len(kb.rows.table("evidence"))), ("a>x", 1))

    def test_the_version_a_person_kept_wins(self) -> None:  # T4
        a = KB(rows_of(evidence=[proof("node:x"), proof("node:x", 2)], review=[verdict("node:x", 1, "refuted")])).delete("node:x", now="2026-09")
        kept = rows_of("a m z", node=[node("x", "text of the other")], evidence=[proof("node:x")], review=[verdict("node:x", 1, "unresolved")])
        kb = a.with_(KB(rows_of()), kept)
        self.assertEqual(ids(kb.shown()), "a m z")
        kb.write(now="2026-05").restore("node:x")
        self.assertEqual(kb.rows.by_key("node")[("x",)]["summary"], "text of the other")
        self.assertEqual([e["seq"] for e in kb.rows.table("evidence")], [1])  # its own evidence, not that of the other text
        self.assertEqual([(r["round"], r["verdict"]) for r in kb.rows.table("review")], [(1, "refuted"), (2, "unresolved")])  # none is lost

    def test_two_deletions_that_need_each_other_come_back_together(self) -> None:  # T5
        base = rows_of("a m x", "a>x")
        a, b = KB(base).delete("node:a"), KB(base).delete("node:x")
        kb = a.with_(b, rows_of("m"))
        self.refused(kb, "add to the command: node:x", "node:a")
        self.refused(kb, "add to the command: node:a", "node:x")
        self.assertEqual((ids(kb.restore("node:a", "node:x").rows), ends(kb.rows)), ("a m x", "a>x"))

    def test_the_other_end_can_be_purged(self) -> None:
        kb = KB(rows_of("a m x", "a>x")).delete("node:a").delete("node:x")
        old = kb.deleted.lines()  # an older branch brings the text back
        kb.deleted = Deletions([*kb.deleted.purge(["node:x"], "2026-04").lines(), *old])
        self.assertEqual((ids(kb.restore("node:a").rows), ends(kb.rows), kb.behind), ("a m", "", {}))

    def test_what_came_in_after_a_lost_key_was_settled_comes_back_too(self) -> None:
        a = KB(rows_of()).delete("node:x").restore("node:x")
        kb = a.with_(KB(rows_of()).delete("node:x"), rows_of("a m z")).delete("node:x")
        kb.rows = rows_of("a m z", "a>x")
        self.assertEqual((ends(kb.write().rows), ids(kb.restore("node:x").rows), ends(kb.rows)), ("", "a m x z", "a>x"))

    def test_a_relation_deleted_by_itself_does_not_come_back_with_its_node(self) -> None:
        base = rows_of("a m x", "a>x")
        kb = KB(base).delete("node:x").with_(KB(base).delete(key_of("a>x")), rows_of("a m"))
        both = kb.branch().restore("node:x", key_of("a>x"))
        self.assertEqual((ends(both.rows), both.behind), ("a>x", {}))
        kb.restore("node:x")
        self.assertEqual((ids(kb.rows), ends(kb.rows), kb.behind), ("a m x", "", {key_of("a>x"): "it is deleted itself"}))

    def test_a_move_applies_only_to_deletions_before_it(self) -> None:  # T6
        moves = [Move("m1", {"x": "c2"})]
        kb = KB(rows_of("a c2 m x"), Deletions([], moves)).delete("node:x")
        self.assertEqual((ids(kb.shown()), kb.deleted.status("node:x"), kb.deleted.status("node:c2")), ("a c2 m", DELETED, LIVE))
        self.assertEqual(ids(kb.restore("node:x").rows), "a c2 m x")

    def test_moves_go_in_the_order_they_were_made(self) -> None:
        there, back = Move("m9", {"x": "y"}), Move("m1", {"y": "x"}, frozenset({"m9"}))
        self.assertEqual([m.name for m in in_order([back, there])], ["m9", "m1"])
        old = KB(rows_of()).delete("node:x").deleted.lines()
        self.assertEqual(Deletions(old, [back, there]).keys(), {"node:x"})
        circle = [Move("p", {}, frozenset({"q"})), Move("q", {}, frozenset({"p"}))]
        self.assertEqual([m.name for m in in_order(circle)], ["p", "q"])

    def test_the_times_come_back_as_they_were(self) -> None:
        times = {"node:x": ("2026-01", "2026-02"), key_of("a>x"): ("2026-01", None), "node:m": ("2026-01", "2026-01")}
        kb = KB(rows_of(edges="a>x")).delete("node:x", times=times).restore("node:x")
        self.assertEqual(kb.times, {k: times[k] for k in ("node:x", key_of("a>x"))})

    def test_older_content_goes_through_the_steps_it_has_not_seen(self) -> None:
        asked = []

        def upgrade(rows: Rows, applied: Any) -> Rows:
            asked.append(list(applied))
            rows.set_table("node", [{**r, "label": "new " + r["label"]} for r in rows.table("node")])
            return rows

        kb = KB(rows_of()).delete("node:x", applied=["0001"], times={"node:x": ("2026-01", "2026-02")}).restore("node:x", upgrade=upgrade)
        self.assertEqual(kb.times, {"node:x": ("2026-01", "2026-06")})  # that is a change
        self.assertEqual((asked, kb.rows.by_key("node")[("x",)]["label"]), ([["0001"]], "new x"))

    def test_a_row_the_pack_no_longer_takes_is_refused(self) -> None:
        def upgrade(rows: Rows, _: Any) -> Rows:
            rows.set_table("node", [{**r, "type": "nothing"} for r in rows.table("node")])
            return rows

        with self.assertRaisesRegex(RestoreError, "does not fit any more"):
            KB(rows_of()).delete("node:x").restore("node:x", upgrade=upgrade)

    def test_a_row_whose_source_is_gone_stays(self) -> None:
        def without_source(kb: KB) -> KB:
            kb.rows.set_table("source", [])
            return kb

        key = key_of("a>x")
        kb = without_source(KB(rows_of(edges="a>x", evidence=[proof(key)])).delete("node:x")).restore("node:x")
        self.assertEqual((ids(kb.rows), kb.behind), ("a m x z", {key: "the source s is gone"}))
        self.refused(without_source(KB(rows_of(evidence=[proof("node:x")])).delete("node:x")), "the source s is gone", "node:x")

    def test_two_decisions_are_never_in_force_without_a_word(self) -> None:
        def valid(name: str) -> dict[str, Any]:
            return node(name, kind="decision", state="valid", decided_on="2026-01-05", decided_by="product owner")

        link = key_of("new>old", "replaces")
        said = [proof("node:old"), proof("node:new")]
        full = rows_of("", node=[valid("old"), valid("new")], edge=[edge("new>old", "replaces")], evidence=[*said, proof(link, source="t")],
                       source=[{"name": "t", "kind": "doc", "location": ".", "main_branch": "", "settings_json": "{}"}])
        for key in ("node:old", "node:new"):
            with self.subTest(key):
                self.assertEqual(ends(KB(full).delete(key).restore(key).rows), "new>old")
                kb = KB(full).delete(key)
                kb.rows.set_table("source", [s for s in kb.rows.table("source") if s["name"] == "s"])
                self.refused(kb, "both decisions would be in force", key)

    def test_content_is_read_as_it_was_written(self) -> None:
        kb = KB(self.everything()).delete("node:x", times={key_of("a>x"): ("2026-01", None)}, applied=["0001"])
        text = kb.deleted.lines()[0]["content"]
        self.assertEqual(Content.read(text).to_json(), text)
        self.assertFalse(Content.read(None))

    def test_the_order_of_the_lines_does_not_matter(self) -> None:
        a = KB(rows_of()).delete("node:x").restore("node:x").delete("node:x", "node:m")
        b = KB(rows_of(edges="a>x")).delete("node:x")
        lines = [*a.deleted.lines(), *b.deleted.lines()]
        self.assertEqual(Deletions(lines).lines(), Deletions([*reversed(lines), *lines]).lines())


if __name__ == "__main__":
    unittest.main()
