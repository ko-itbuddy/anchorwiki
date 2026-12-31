"""Regression tests for v0.9.1 query scaling, batched prefetch, and direct upsert."""

from __future__ import annotations

import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - isolated settings
from hosted import accept_places  # noqa: E402
from gungye_wiki.adapters.cache.sqlite_cache import SqliteSourceCache  # noqa: E402
from gungye_wiki.adapters.store.opened import ask_chunked, pad_in_bucket  # noqa: E402
from gungye_wiki.adapters.store.rows import Writing  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, validate_store_rows  # noqa: E402
from gungye_wiki.adapters.store.sync import Change, apply  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from scripts import add_source, answer, init, query, update  # noqa: E402
from tests.old_form import git  # noqa: E402


def _build_wiki(home: Path, n: int) -> Path:
    src, kb = home / "shop", home / "wiki" / "kb"
    src.mkdir(parents=True)
    for i in range(n):
        call = f"    return step_{i - 1}(start) + {i}\n" if i else "    return start\n"
        head = f"from part_{i - 1} import step_{i - 1}\n\n\n" if i else ""
        (src / f"part_{i}.py").write_text(f"{head}def step_{i}(start: int) -> int:\n{call}", encoding="utf-8")
    (src / "rules.md").write_text(
        "".join(f"# Loans of kind {i}\n\nA book of kind {i} may be kept for {i + 3} days.\n\n" for i in range(n)),
        encoding="utf-8",
    )
    for args in (("init", "-q", "-b", "main"), ("add", "."), ("commit", "-qm", "first")):
        git(src, *args)
    return kb


def _run(cmd, *args: str) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(out):
        code = cmd.main(list(args))
    return code, out.getvalue()


class QueryScalingTest(unittest.TestCase):
    def test_answer_prefetches_superseded_and_cache_reuses_connection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            kb = _build_wiki(home, 20)
            accept_places(self, kb, home)
            self.assertEqual(_run(init, "--pack", "packs/code-repo", "--kb", str(kb))[0], 0)
            self.assertEqual(_run(add_source, "shop", str(home / "shop"), "--kind", "code", "--kb", str(kb))[0], 0)
            self.assertEqual(_run(add_source, "rules", str(home / "shop"), "--kind", "doc", "--kb", str(kb))[0], 0)
            self.assertEqual(_run(update, "--kb", str(kb))[0], 0)
            # Warm once so the view DB and findings DB exist.
            self.assertEqual(_run(answer, "how long may I keep a book of kind 3", "--kb", str(kb))[0], 0)

            real_connect = sqlite3.connect
            sup_calls = 0
            cache_opens = 0
            temp_btrees = 0

            def traced_connect(path: str | Path, *args: object, **kwargs: object) -> sqlite3.Connection:
                nonlocal sup_calls, cache_opens, temp_btrees
                s_path = str(path)
                if "cache-2.db" in s_path:
                    cache_opens += 1
                conn = real_connect(path, *args, **kwargs)

                def on_sql(sql: str) -> None:
                    nonlocal sup_calls, temp_btrees
                    if '"finding_superseded"' in sql and sql.lstrip().upper().startswith("SELECT"):
                        sup_calls += 1
                    if "USE TEMP B-TREE" in sql:
                        temp_btrees += 1

                conn.set_trace_callback(on_sql)
                return conn

            with mock.patch.object(sqlite3, "connect", traced_connect):
                code, said = _run(answer, "how long may I keep a book of kind 3", "--kb", str(kb))
            self.assertEqual(code, 0, said)
            self.assertLessEqual(sup_calls, 5, f"expected batched finding_superseded prefetch, got {sup_calls}")
            self.assertLessEqual(cache_opens, 4, f"expected reused cache connection, got {cache_opens}")

            # Verify query also stays clean.
            sup_calls = 0
            with mock.patch.object(sqlite3, "connect", traced_connect):
                code, said = _run(query, "how long may I keep a book of kind 3", "--kb", str(kb))
            self.assertEqual(code, 0, said)
            self.assertLessEqual(sup_calls, 5, f"expected batched finding_superseded prefetch, got {sup_calls}")

    def test_direct_upsert_updates_subtype_and_row_time(self) -> None:
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        rows = Rows.empty()
        rows.set_table("source", [{"name": "s", "kind": "code", "location": "s", "main_branch": "main", "settings_json": "{}"}])
        rows.set_table("node", [{
            "id": "function.s/a.py::f", "type": "function", "label": "f", "summary": "v1",
            "origin": "extract", "confidence": "tool-checked",
            "attrs_json": json.dumps({"language": "python", "path": "a.py", "symbol": "f"}, sort_keys=True),
        }])
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "kb.db"
            SqliteStore(str(db_path)).rebuild(rows, pack, "fp1", uids={})
            with closing(sqlite3.connect(db_path, isolation_level=None)) as conn:
                conn.execute("PRAGMA foreign_keys = ON")
                uid = int(conn.execute("SELECT uid FROM node WHERE id = ?", ("function.s/a.py::f",)).fetchone()[0])
                db = Writing(conn)
                updated_node = {
                    **rows.table("node")[0],
                    "summary": "v2",
                    "attrs_json": json.dumps({"language": "python", "path": "b.py", "symbol": "f"}, sort_keys=True),
                }
                with db.atomic():
                    apply(db, pack, Change(rows={"node": {uid: updated_node}}, dates={uid: ["2026-01-01", "2026-01-02", 0]}))
                path_val = conn.execute("SELECT path FROM node_function_row WHERE node_uid = ?", (uid,)).fetchone()
                self.assertEqual(path_val, ("b.py",))
                rt_val = conn.execute("SELECT created_at, updated_at, elsewhere FROM row_time WHERE uid = ?", (uid,)).fetchone()
                self.assertEqual(rt_val, ("2026-01-01", "2026-01-02", 0))
                # Re-upsert same date and clear date via None.
                with db.atomic():
                    apply(db, pack, Change(rows={"node": {uid: updated_node}}, dates={uid: ["2026-01-01", "2026-01-03", 1]}))
                self.assertEqual(
                    conn.execute("SELECT updated_at, elsewhere FROM row_time WHERE uid = ?", (uid,)).fetchone(),
                    ("2026-01-03", 1),
                )
                with db.atomic():
                    apply(db, pack, Change(dates={uid: None}))
                self.assertIsNone(conn.execute("SELECT 1 FROM row_time WHERE uid = ?", (uid,)).fetchone())
        # validate_store_rows reuses thread-local schema without error.
        self.assertEqual(validate_store_rows(pack, rows, {}), [])

    def test_cache_reading_context_reuses_one_connection_and_has_lru_index(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cache = SqliteSourceCache(cache_dir=Path(td))
            opens = 0
            real_connect = sqlite3.connect

            def counting_connect(*args: object, **kwargs: object) -> sqlite3.Connection:
                nonlocal opens
                opens += 1
                return real_connect(*args, **kwargs)

            with mock.patch.object(sqlite3, "connect", counting_connect), cache.reading():
                for i in range(5):
                    cache.put(f"k{i}", "a.py", f"text {i}", {"source": "s", "kind": "code", "anchor_json": "{}"})
                    self.assertEqual(cache.get(f"k{i}", "a.py"), f"text {i}")
            self.assertEqual(opens, 1)
            with closing(sqlite3.connect(cache.db_path)) as conn:
                plan = " ".join(
                    row[3]
                    for row in conn.execute("EXPLAIN QUERY PLAN SELECT key, byte_size FROM cache_entry ORDER BY last_read_seq, key")
                )
            self.assertNotIn("USE TEMP B-TREE", plan)

    def test_jpa_bucketed_in_edges_only_and_session_cache(self) -> None:
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        rows = Rows.empty()
        rows.set_table("source", [{"name": "s", "kind": "code", "location": "s", "main_branch": "main", "settings_json": "{}"}])
        nodes = [
            {
                "id": f"function.s/m.py::f{i}", "type": "function", "label": f"f{i}", "summary": f"fn {i}",
                "origin": "extract", "confidence": "tool-checked",
                "attrs_json": json.dumps({"language": "python", "path": "m.py", "symbol": f"f{i}"}, sort_keys=True),
            }
            for i in range(6)
        ]
        rows.set_table("node", nodes)
        edges = [
            {"src": "function.s/m.py::f0", "rel": "calls", "dst": "function.s/m.py::f1", "origin": "extract", "confidence": "tool-checked"},
            {"src": "function.s/m.py::f1", "rel": "calls", "dst": "function.s/m.py::f2", "origin": "extract", "confidence": "tool-checked"},
            {"src": "function.s/m.py::f2", "rel": "overrides", "dst": "function.s/m.py::f3", "origin": "extract", "confidence": "tool-checked"},
            {"src": "function.s/m.py::f4", "rel": "calls", "dst": "function.s/m.py::f0", "origin": "extract", "confidence": "tool-checked"},
        ]
        rows.set_table("edge", edges)

        # Bucket padding invariants across boundary sizes.
        for n in (0, 1, 2, 3, 5, 17, 129, 500, 520):
            sample = list(range(n))
            padded = pad_in_bucket(sample, 500)
            self.assertEqual(set(padded), set(sample))
            self.assertGreaterEqual(len(padded), n)
            if 0 < n <= 256:
                self.assertIn(len(padded), (1, 2, 4, 8, 16, 32, 64, 128, 256))

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "kb.db"
            store = SqliteStore(str(db_path))
            store.rebuild(rows, pack, "fp-jpa", uids={})

            # edges_of matches neighbours()[1] and skips node subtype hydration.
            statements: list[str] = []
            real_connect = store._connect

            def traced() -> sqlite3.Connection:
                conn = real_connect()
                conn.set_trace_callback(statements.append)
                return conn

            with mock.patch.object(store, "_connect", traced):
                only_edges = store.edges_of(["function.s/m.py::f0"], direction="both", depth=2)
            self.assertFalse(any('"node_function_row"' in s for s in statements), statements)
            self.assertEqual(only_edges, store.neighbours(["function.s/m.py::f0"], direction="both", depth=2)[1])

            # Empty rel collection matches no edges; multi-rel collection uses covering index.
            self.assertEqual(store.edges_of(["function.s/m.py::f0"], rel=(), direction="both", depth=2), [])
            n_empty, e_empty = store.neighbours(["function.s/m.py::f0"], rel=(), direction="both", depth=2)
            self.assertEqual([n["id"] for n in n_empty], ["function.s/m.py::f0"])
            self.assertEqual(e_empty, [])

            statements.clear()
            with mock.patch.object(store, "_connect", traced):
                multi = store.neighbours(["function.s/m.py::f2"], rel=("calls", "overrides"), direction="both", depth=1)[1]
            self.assertEqual(len(multi), 2)
            with closing(sqlite3.connect(db_path, isolation_level=None)) as conn:
                plans = [
                    str(r[3])
                    for s in statements
                    if s.lstrip().upper().startswith("SELECT") and '"edge_row"' in s
                    for r in conn.execute(f"EXPLAIN QUERY PLAN {s}")
                ]
            self.assertTrue(any("COVERING INDEX edge_by_dst" in p for p in plans), plans)

            # Read-session Identity Map avoids re-querying node_function_row inside reading() and resets after exit.
            statements.clear()
            with mock.patch.object(store, "_connect", traced), store.reading():
                first = store.by_id("node", ["function.s/m.py::f0", "function.s/m.py::f1"])
                sub_after_first = sum('"node_function_row"' in s for s in statements)
                second = store.by_id("node", ["function.s/m.py::f0", "function.s/m.py::f1"])
                sub_after_second = sum('"node_function_row"' in s for s in statements)
                first[0]["label"] = "MUTATED"
                third = store.by_id("node", ["function.s/m.py::f0"])
            self.assertEqual(sub_after_first, 1)
            self.assertEqual(sub_after_second, 1)
            self.assertEqual(third[0]["label"], "f0")
            self.assertEqual([n["id"] for n in second], ["function.s/m.py::f0", "function.s/m.py::f1"])
            self.assertIsNone(store._session_cache)

            # neighbours() passes hydrated node uid_to_id into _assemble_edges (zero extra SELECT uid, id FROM node).
            statements.clear()
            with mock.patch.object(store, "_connect", traced), store.reading():
                n_all, e_all = store.neighbours(["function.s/m.py::f0"], direction="both", depth=2)
            self.assertTrue(n_all and e_all)
            uid_id_selects = sum(
                1 for s in statements
                if s.lstrip().upper().startswith("SELECT") and '"uid", "id"' in s and 'WHERE ("t1"."uid" IN' in s
            )
            self.assertEqual(uid_id_selects, 0, statements)

            # Repeat hydrate() inside reading() issues 0 extra PRAGMA schema_version.
            statements.clear()
            with mock.patch.object(store, "_connect", traced), store.reading():
                store.by_id("node", ["function.s/m.py::f0"])
                sv_after_first = sum("PRAGMA schema_version" in s for s in statements)
                store.by_id("node", ["function.s/m.py::f2"])
                sv_after_second = sum("PRAGMA schema_version" in s for s in statements)
            self.assertEqual(sv_after_first, sv_after_second)

            # evidence_of caches hits (including empty lists) inside reading() and resets on exit.
            statements.clear()
            with mock.patch.object(store, "_connect", traced), store.reading():
                ev1 = store.evidence_of(["node:function.s/m.py::f0"])
                ev_q1 = sum('"evidence"' in s for s in statements)
                ev2 = store.evidence_of(["node:function.s/m.py::f0"])
                ev_q2 = sum('"evidence"' in s for s in statements)
            self.assertEqual(ev1, {"node:function.s/m.py::f0": []})
            self.assertEqual(ev2, ev1)
            self.assertEqual(ev_q1, 1)
            self.assertEqual(ev_q2, 1)
            self.assertIsNone(store._session_cache)

            # GROUP BY COUNT(*) under bucket-padded ask_chunked matches unpadded IN counts.
            import peewee as pw

            edge_tbl = pw.Table("edge_row")
            with closing(sqlite3.connect(db_path, isolation_level=None)) as conn:
                src_uids = [int(u) for (u,) in conn.execute("SELECT uid FROM node ORDER BY uid LIMIT 3").fetchall()]
                padded_rows = ask_chunked(
                    conn,
                    src_uids,
                    lambda ch: edge_tbl.select(edge_tbl.c.src, pw.fn.COUNT(pw.SQL("*"))).where(edge_tbl.c.src.in_(ch)).group_by(edge_tbl.c.src),
                )
                marks = ",".join("?" * len(src_uids))
                exact_rows = conn.execute(f"SELECT src, COUNT(*) FROM edge_row WHERE src IN ({marks}) GROUP BY src", src_uids).fetchall()
            self.assertEqual(sorted(padded_rows), sorted(exact_rows))


if __name__ == "__main__":
    unittest.main()
