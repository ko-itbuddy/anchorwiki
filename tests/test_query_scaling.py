"""Regression tests for v0.9.1 query scaling, batched prefetch, and direct upsert."""

from __future__ import annotations

import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - isolated settings
from hosted import accept_places  # noqa: E402
from kagkit.adapters.cache.sqlite_cache import SqliteSourceCache  # noqa: E402
from kagkit.adapters.store.rows import Writing  # noqa: E402
from kagkit.adapters.store.sqlite_store import SqliteStore, validate_store_rows  # noqa: E402
from kagkit.adapters.store.sync import Change, apply  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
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
            with sqlite3.connect(db_path, isolation_level=None) as conn:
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
            with sqlite3.connect(cache.db_path) as conn:
                plan = " ".join(
                    row[3]
                    for row in conn.execute("EXPLAIN QUERY PLAN SELECT key, byte_size FROM cache_entry ORDER BY last_read_seq, key")
                )
            self.assertNotIn("USE TEMP B-TREE", plan)


if __name__ == "__main__":
    unittest.main()
