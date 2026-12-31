"""After any change of the rows, a database that takes in only the difference says the same as one that is built anew."""

from __future__ import annotations

import json
import random
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from tests.living_codec import example_rows  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.adapters.store.rows import Writing  # noqa: E402
from gungye_wiki.adapters.store.sync import apply, compare  # noqa: E402
from gungye_wiki.domain.model import TABLE_ORDER, Rows, row_pk_tuple  # noqa: E402
from gungye_wiki.domain.record_date import RowTimes  # noqa: E402
from gungye_wiki.domain.row_hash import row_key_for_row  # noqa: E402
from gungye_wiki.domain.row_time import TIMED_TABLES  # noqa: E402
from gungye_wiki.domain.stored_tables import numbers_for  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
WORDS = "주문 환불 쿠폰 order refund Coupon checkRefund 가격 apply_coupon É x".split()
SAME_LINES = ("term_rule", "chunk_node_rule", "node_name", "concept_name", "node_attr", "node_source", "node_review", "item", "row_time", "syncing")


def told(place: Path) -> dict[str, list]:
    """Everything that a database says; the local numbers of the search tables are replaced by what they stand for."""
    with closing(sqlite3.connect(place)) as conn:
        out = {t: sorted(conn.execute(f"SELECT * FROM {t}"), key=repr) for t in (*TABLE_ORDER, *SAME_LINES)}
        for name, sql in {
            "node_fts_key": "SELECT id FROM node_fts_key", "document": "SELECT path FROM document", "known_word": "SELECT word, pairs FROM known_word",
            "chunk_fts_key": "SELECT k.chunk_id, d.path FROM chunk_fts_key k JOIN document d ON d.no = k.document",
            "document_letters": "SELECT l.letters, d.path FROM document_letters l JOIN document d ON d.no = l.document",
            "word_pair": "SELECT p.pair, w.word FROM word_pair p JOIN known_word w ON w.no = p.no",
            "numbers": "SELECT key, value FROM build_info WHERE key IN ('longest_name', 'node_fts_lines', 'chunk_fts_lines')",
        }.items():
            out[name] = sorted(conn.execute(sql))
        for table, key, column in (("node_fts", "node_fts_key", "id"), ("said_fts", "node_fts_key", "id"), ("chunk_fts", "chunk_fts_key", "chunk_id")):
            conn.execute(f"CREATE VIRTUAL TABLE temp.v_{table} USING fts5vocab(main, {table}, instance)")
            out[table] = sorted(conn.execute(f"SELECT v.term, k.{column}, v.col, v.offset FROM temp.v_{table} v LEFT JOIN {key} k ON k.docid = v.doc"), key=repr)
            out[f"{table} counted"] = conn.execute(f"SELECT count(*) FROM {table}_docsize").fetchall()
        out["broken"] = conn.execute("PRAGMA foreign_key_check").fetchall()
    return out


class Changes:
    """Random changes that leave the rows whole."""

    def __init__(self, rows: Rows, seed: int) -> None:
        self.rows, self.r = rows, random.Random(seed)

    def word(self) -> str:
        return " ".join(self.r.choice(WORDS) for _ in range(self.r.randrange(1, 3))) + self.r.choice(["", "", str(self.r.randrange(5))])

    def cut(self, table: str, bad) -> None:
        self.rows.set_table(table, [x for x in self.rows.table(table) if not bad(x)])

    def forget(self, *keys: str) -> None:
        self.cut("evidence", lambda x: x["row_key"] in keys)
        self.cut("review", lambda x: x["row_key"] in keys)

    def drop(self, table: str, bad) -> None:
        self.forget(*(row_key_for_row(table, x) for x in self.rows.table(table) if bad(x)))
        self.cut(table, bad)

    def drop_node(self, node: str) -> None:
        self.drop("edge", lambda e: node in (e["src"], e["dst"]))
        for table in ("node_concept", "chunk_node"):
            self.drop(table, lambda x: x["node_id"] == node)
        self.drop("node", lambda x: x["id"] == node)

    def step(self) -> str:
        rows, r = self.rows, self.r
        node = r.choice([n for n in rows.table("node") if n["type"] == "function"] or rows.table("node"))
        kind = r.choice(["new", "label", "attrs", "drop", "rename", "edge", "concept", "drop concept", "term", "say", "text", "passage", "drop passage", "review", "evidence"])
        drawn = {"origin": "extract", "confidence": "heuristic"}
        if kind == "new":
            name = f"fn.new::{r.choice(WORDS)}_{r.randrange(9)}"
            rows.upsert("node", {"id": name, "type": "function", "label": self.word(), "summary": self.word(), "attrs_json": json.dumps({"path": "new.py", "symbol": r.choice(WORDS)}), **drawn})
        elif kind == "label":
            rows.upsert("node", {**node, r.choice(["label", "summary"]): self.word()})
        elif kind == "attrs" and node["type"] == "function":
            rows.upsert("node", {**node, "attrs_json": json.dumps({"path": "a.py", "symbol": self.word()})})
        elif kind == "drop":
            self.drop_node(node["id"])
        elif kind == "rename":  # another name, the same number
            self.renamed = node["id"], f"{node['id']}x"
            for table, columns in (("node", ["id"]), ("edge", ["src", "dst"]), ("node_concept", ["node_id"]), ("chunk_node", ["node_id"])):
                rows.set_table(table, [{**x, **{c: self.renamed[1] for c in columns if x[c] == self.renamed[0]}} for x in rows.table(table)])
            keys = {row_key_for_row(t, x) for t in TIMED_TABLES for x in rows.table(t)}
            for table in ("evidence", "review"):
                moved = [{**x, "row_key": x["row_key"] if x["row_key"] in keys else x["row_key"].replace(*self.renamed)} for x in rows.table(table)]
                rows.set_table(table, [x for x in moved if x["row_key"] in keys])
        elif kind == "edge":
            other = r.choice([n for n in rows.table("node") if n["type"] == "function" and n["id"] != node["id"]] or [node])
            if node["type"] == other["type"] == "function" and node["id"] != other["id"]:
                rows.upsert("edge", {"src": node["id"], "rel": "calls", "dst": other["id"], **drawn})
        elif kind == "concept":
            rows.upsert("concept", {"key": f"c{r.randrange(6)}", "phrase": self.word(), "confidence": "heuristic"})
        elif kind == "drop concept" and rows.table("concept"):
            key = r.choice(rows.table("concept"))["key"]
            for table, column in (("term", "concept"), ("node_concept", "concept"), ("concept_rel", "src"), ("concept_rel", "dst"), ("concept", "key")):
                self.drop(table, lambda x: x[column] == key)
        elif kind == "term" and rows.table("concept"):
            rows.upsert("term", {"term": self.word().lower(), "concept": r.choice(rows.table("concept"))["key"], "origin": "agent", "evidence": "", "confidence": r.choice(["heuristic", "confirmed"])})
        elif kind == "say":
            rows.upsert("concept", {"key": f"say.{node['id']}", "phrase": "", "confidence": "heuristic"})
            rows.upsert("term", {"term": self.word().lower(), "concept": f"say.{node['id']}", "origin": "agent", "evidence": "", "confidence": "heuristic"})
            rows.upsert("node_concept", {"node_id": node["id"], "concept": f"say.{node['id']}", "evidence": "", "confidence": "heuristic"})
        elif kind == "text" and rows.table("chunk"):
            rows.upsert("chunk", {**r.choice(rows.table("chunk")), "text": f"{self.word()} {node['label']} {self.word()}"})
        elif kind == "passage" and rows.table("source"):
            source = rows.table("source")[0]["name"]
            doc = f"new/{r.randrange(4)}.md"
            rows.upsert("chunk", {"chunk_id": f"{source}#{doc}#{r.randrange(3)}", "source": source, "locator_json": json.dumps({"doc_id": doc}), "anchor_json": "{}", "parent_id": None, "text": self.word()})
        elif kind == "drop passage" and rows.table("chunk"):
            chunk = r.choice(rows.table("chunk"))["chunk_id"]
            self.drop("chunk_node", lambda x: x["chunk_id"] == chunk)
            rows.set_table("chunk", [{**x, "parent_id": None if x["parent_id"] == chunk else x["parent_id"]} for x in rows.table("chunk") if x["chunk_id"] != chunk])
        elif kind == "review":
            key = f"node:{node['id']}"
            rounds = [x["round"] for x in rows.table("review") if x["row_key"] == key]
            rows.upsert("review", {"row_key": key, "round": max(rounds, default=0) + 1, "verdict": r.choice(["pass", "refuted"]), "row_sha256": "a" * 64, "reason": "", "reviewer_checklist_version": "1", "reviewed_at": "2026-12-01T00:00:00+00:00"})
        elif kind == "evidence":
            self.cut("evidence", lambda x: x["row_key"] == f"node:{node['id']}" and x["seq"] > 1)
        return kind


class SyncOfRows(unittest.TestCase):
    def setUp(self) -> None:
        self.maxDiff = 2000
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.rows = example_rows("shop")
        self.uids = numbers_for(self.rows, {})

    def build(self, name: str, dates: RowTimes) -> Path:
        store = SqliteStore(str(self.folder / name))
        store.rebuild(self.rows, PACK, "x", discard=True, uids=self.uids, dates=dates)
        return store.db_path

    def dates(self, r: random.Random) -> RowTimes:
        return RowTimes("2026-01-01", {
            row_key_for_row(t, x): [f"2026-01-0{r.randrange(1, 9)}T00:00:00+00:00", None, r.random() < 0.5] for t in TIMED_TABLES for x in self.rows.table(t) if r.random() < 0.7})

    def sync(self, place: Path, dates: RowTimes) -> int:
        with closing(sqlite3.connect(place, isolation_level=None)) as conn:
            conn.execute("PRAGMA foreign_keys = ON")
            db = Writing(conn)
            with db.atomic():
                change = compare(conn, self.rows, self.uids, dates)
                apply(db, PACK, change)
            return len(change)

    def test_random_changes_give_the_same_as_a_full_build(self) -> None:
        seen = set()
        for seed in range(3):
            self.setUp()
            changes, dates = Changes(self.rows, seed), RowTimes("2026-01-01", {})
            place = self.build("kept", dates)
            for at in range(12):
                kinds = [changes.step() for _ in range(changes.r.choice([1, 1, 2, 5]))]
                seen |= set(kinds)
                if "rename" in kinds:
                    was, now = changes.renamed
                    self.uids |= {("node", (now,)): self.uids.pop(("node", (was,)))} if ("node", (was,)) in self.uids else {}
                self.uids = numbers_for(self.rows, {k: v for k, v in self.uids.items() if k in {(t, row_pk_tuple(t, x)) for t in TABLE_ORDER for x in self.rows.table(t)}})
                dates = self.dates(changes.r)
                self.sync(place, dates)
                fresh, kept = told(self.build("fresh", dates)), told(place)
                for name in fresh:
                    self.assertEqual(kept[name], fresh[name], f"seed {seed}, step {at}, {kinds}: {name}")
                self.assertEqual(self.sync(place, dates), 0, "nothing is left to do")
        self.assertGreater(len(seen), 12)

    def test_another_number_for_the_same_name_takes_everything_along(self) -> None:
        dates = RowTimes("2026-01-01", {})
        place = self.build("kept", dates)
        node = next(e["src"] for e in self.rows.table("edge"))
        self.uids[("node", (node,))] = 77
        self.sync(place, dates)
        self.assertEqual(told(place), told(self.build("fresh", dates)))

    def test_the_same_number_with_another_name_keeps_its_times(self) -> None:
        old = next(e["src"] for e in self.rows.table("edge") if e["src"].startswith("fn."))
        key, now = f"node:{old}", ["2026-01-05T00:00:00+00:00", None, False]
        place = self.build("kept", RowTimes("2026-01-01", {key: now}))
        self.uids[("node", ("fn.new::name",))] = number = self.uids.pop(("node", (old,)))
        for table, columns in (("node", ("id",)), ("edge", ("src", "dst")), ("node_concept", ("node_id",)), ("chunk_node", ("node_id",))):
            for row in self.rows.table(table):
                before = row_pk_tuple(table, row)
                row.update({c: "fn.new::name" for c in columns if row[c] == old})
                if (table, before) in self.uids:
                    self.uids[(table, row_pk_tuple(table, row))] = self.uids.pop((table, before))
        for table in ("evidence", "review"):
            self.rows.set_table(table, [r for r in self.rows.table(table) if old not in r["row_key"]])
        with closing(sqlite3.connect(place, isolation_level=None)) as conn:
            conn.execute("PRAGMA foreign_keys = ON")
            db = Writing(conn)
            with db.atomic():
                apply(db, PACK, compare(conn, self.rows, self.uids, None))
            self.assertEqual(conn.execute("SELECT id FROM node WHERE uid = ?", (number,)).fetchone(), ("fn.new::name",))
            self.assertEqual(conn.execute("SELECT created_at, updated_at, elsewhere FROM row_time WHERE uid = ?", (number,)).fetchone(), tuple(now))
            self.assertEqual(conn.execute("SELECT 1 FROM row_time WHERE uid = ?", (number,)).fetchall(), [(1,)])

    def test_a_passage_gets_the_number_of_a_parent_that_comes_with_it(self) -> None:
        dates = RowTimes("2026-01-01", {})
        place, first = self.build("kept", dates), self.rows.table("chunk")[0]
        below, above = ({**first, "chunk_id": f"{first['chunk_id']}-{name}", "parent_id": None} for name in ("below", "above"))
        self.rows.set_table("chunk", [*self.rows.table("chunk"), {**below, "parent_id": above["chunk_id"]}, above])
        self.uids = numbers_for(self.rows, self.uids)
        self.sync(place, dates)
        self.assertEqual(told(place), told(self.build("fresh", dates)))

    def test_another_type_has_to_fit_the_relations_that_stay(self) -> None:
        dates = RowTimes("2026-01-01", {})
        place = self.build("kept", dates)
        before = told(place)
        edge = next(e for e in self.rows.table("edge") if e["rel"] == "calls")
        for node in self.rows.table("node"):
            if node["id"] == edge["dst"]:
                node.update(type="policy_rule", attrs_json=json.dumps({"doc_id": "d.md", "section": "s"}))
        with self.assertRaisesRegex(sqlite3.IntegrityError, "end_type|evidence_kind"):
            self.sync(place, dates)
        self.assertEqual(told(place), before)

    def test_a_broken_row_leaves_the_database_as_it_was(self) -> None:
        place = self.build("kept", RowTimes("2026-01-01", {}))
        before = told(place)
        edge = {**self.rows.table("edge")[0], "dst": "fn.none"}
        self.rows.set_table("edge", [edge, *self.rows.table("edge")[1:]])
        self.uids = numbers_for(self.rows, self.uids)
        with self.assertRaises(sqlite3.IntegrityError):
            self.sync(place, RowTimes("2026-01-01", {}))
        self.assertEqual(told(place), before)


if __name__ == "__main__":
    unittest.main()
