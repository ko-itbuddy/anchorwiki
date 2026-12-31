"""Tests for #369 full DB normalization (sqldump-6, zero *_json columns, CTI tables, pw.chunked IN)."""

from __future__ import annotations

import contextlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.cache.sqlite_cache import SqliteSourceCache
from gungye_wiki.adapters.codec import sqldump6
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.store.findings_store import FindingsStore
from gungye_wiki.adapters.store.sqlite_store import SqliteStore
from gungye_wiki.domain.model import Rows

ROOT = Path(__file__).resolve().parents[1]


def _json_columns(db_path: Path) -> list[str]:
    conn = sqlite3.connect(str(db_path))
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_schema WHERE type IN ('table', 'view')")]
        bad: list[str] = []
        for tbl in tables:
            for row in conn.execute(f'PRAGMA table_info("{tbl}")'):
                col = str(row[1])
                if col.endswith("_json") or (tbl.startswith("finding") and col == "said"):
                    bad.append(f"{tbl}.{col}")
        return bad
    finally:
        conn.close()


def _json_sql_funcs(db_path: Path) -> list[str]:
    conn = sqlite3.connect(str(db_path))
    try:
        bad: list[str] = []
        for name, sql in conn.execute("SELECT name, sql FROM sqlite_schema WHERE sql IS NOT NULL"):
            for fn in ("json_valid", "json_extract", "json_each", "json_group_array"):
                if fn in sql:
                    bad.append(f"{name}:{fn}")
        return bad
    finally:
        conn.close()


def _sample_rows() -> Rows:
    return Rows({
        "source": [
            {
                "name": "app",
                "kind": "code",
                "location": ".",
                "main_branch": "main",
                "settings_json": json.dumps({"repository": "https://example.com/repo.git", "tags": ["a", "b"]}),
            }
        ],
        "node": [
            {
                "id": "fn.app/a.py::run",
                "type": "function",
                "label": "run",
                "summary": "Runs job",
                "attrs_json": json.dumps({"path": "a.py", "symbol": "run", "language": "python"}),
                "origin": "extract",
                "confidence": "tool-checked",
            },
            {
                "id": "tbl.main.public.orders",
                "type": "table",
                "label": "orders",
                "summary": "Orders table",
                "attrs_json": json.dumps({"database": "main", "schema": "public", "incomplete": True}),
                "origin": "extract",
                "confidence": "tool-checked",
            },
            {
                "id": "fld.app/a.py::total",
                "type": "field",
                "label": "total",
                "summary": "Order total",
                "attrs_json": json.dumps({"path": "a.py", "symbol": "total", "type": "int", "name": "total", "side": "request"}),
                "origin": "extract",
                "confidence": "tool-checked",
            },
        ],
        "edge": [
            {
                "src": "fn.app/a.py::run",
                "rel": "uses_value",
                "dst": "fld.app/a.py::total",
                "origin": "extract",
                "confidence": "tool-checked",
                "attrs_json": json.dumps({"if_empty": "fail"}),
            }
        ],
        "evidence": [
            {
                "row_key": "node:fn.app/a.py::run",
                "seq": 1,
                "kind": "code",
                "source": "app",
                "locator_json": json.dumps({"path": "a.py", "line": 1, "line_end": 10, "symbol": "run"}),
                "anchor_json": json.dumps({"commit": "a" * 40, "sha256": "b" * 64}),
            }
        ],
        "chunk": [
            {
                "chunk_id": "ch.app.1",
                "source": "app",
                "locator_json": json.dumps({"doc_id": "README.md", "section": "Intro", "paragraph": 1}),
                "anchor_json": json.dumps({"sha256": "c" * 64}),
                "parent_id": None,
                "text": "Hello Gungye Wiki normalization",
            }
        ],
    })


def _write_mini_pack(pack_dir: Path, *, name: str, types_toml: str) -> None:
    pack_dir.mkdir(parents=True, exist_ok=True)
    (pack_dir / "pack.toml").write_text(
        f'name = "{name}"\nversion = "0.1.0"\ndescription_ko = "{name}"\nchecklist_version = "1"\n\n'
        '[budget]\nmax_steps = 12\nmax_rows = 200\n',
        encoding="utf-8",
    )
    if "[rels." not in types_toml:
        types_toml = types_toml + '\n[rels.links]\nlabel_ko = "links"\nsrc = ["thing"]\ndst = ["thing"]\n'
    (pack_dir / "types.toml").write_text(types_toml, encoding="utf-8")
    (pack_dir / "evidence.toml").write_text(
        '[kinds.doc]\nadapter = "doc"\nnode_types = ["thing"]\n'
        'locator_schema = { doc_id = "text", section = "text", paragraph = "int" }\nauthority = 2\n',
        encoding="utf-8",
    )
    (pack_dir / "extract.toml").write_text(
        '[[chunkers]]\nname = "md"\nsource_kind = "doc"\nglobs = ["*.md"]\nstrategy = "markdown_sections"\n',
        encoding="utf-8",
    )
    (pack_dir / "terms.toml").write_text("", encoding="utf-8")
    (pack_dir / "reviewer.md").write_text("# Checklist\n", encoding="utf-8")
    mig_dir = pack_dir / "migrations"
    mig_dir.mkdir(exist_ok=True)
    (mig_dir / "0001_init.toml").write_text('description = "Initial schema"\nsteps = []\n', encoding="utf-8")
    ex_dir = pack_dir / "examples"
    ex_dir.mkdir(exist_ok=True)
    (ex_dir / "eval.json").write_text("[]\n", encoding="utf-8")


class Sqldump6NormalizationTest(unittest.TestCase):
    def test_zero_json_columns_across_store_findings_and_cache(self) -> None:
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)
            kb_db = top / "kb.db"
            store = SqliteStore(str(kb_db))
            store.rebuild(_sample_rows(), pack, "fp-1")
            self.assertEqual(_json_columns(kb_db), [])
            self.assertEqual(_json_sql_funcs(kb_db), [])

            conn = sqlite3.connect(str(kb_db))
            try:
                fn_rows = conn.execute("SELECT node_id FROM node_function WHERE language = 'python'").fetchall()
                self.assertEqual(fn_rows, [("fn.app/a.py::run",)])
                edge_rows = conn.execute("SELECT src, if_empty FROM edge_uses_value").fetchall()
                self.assertEqual(edge_rows, [("fn.app/a.py::run", "fail")])
            finally:
                conn.close()

            findings_db = top / "findings.db"
            fs = FindingsStore(str(findings_db))
            fs.write_findings([
                ("refuted", "node:x", 1),
                ("noticed", "doc:1", "2026-12-27T00:00:00Z"),
                ("refuted-at", "fn.a", ["edge:a|calls|b"]),
                ("superseded", "node:a", {"1": "new.md"}),
            ])
            self.assertEqual(_json_columns(findings_db), [])
            self.assertEqual(_json_sql_funcs(findings_db), [])

            cache_dir = top / "cache"
            cache = SqliteSourceCache(cache_dir)
            ok, _ = cache.put("k1", "a.md", "plain text", {"source": "app", "kind": "doc", "anchor_json": '{"sha256":"abc"}'})
            self.assertTrue(ok)
            self.assertEqual(_json_columns(cache_dir / "cache-2.db"), [])
            self.assertEqual(_json_sql_funcs(cache_dir / "cache-2.db"), [])

    def test_chunked_in_exceeds_sqlite_variable_limit(self) -> None:
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)
            nodes = [
                {
                    "id": f"fn.app/m.py::f{i}",
                    "type": "function",
                    "label": f"f{i}",
                    "summary": "s",
                    "attrs_json": json.dumps({"path": "m.py", "symbol": f"f{i}", "language": "python"}),
                    "origin": "extract",
                    "confidence": "tool-checked",
                }
                for i in range(1500)
            ]
            store = SqliteStore(str(top / "kb.db"))
            store.rebuild(Rows({"node": nodes}), pack, "fp-many")
            ids = [n["id"] for n in nodes]
            self.assertEqual(len(store.by_id("node", ids)), 1500)
            self.assertEqual(len(store.evidence_of([f"node:{i}" for i in ids])), 1500)

            fs = FindingsStore(str(top / "findings.db"))
            fs.write_findings([("refuted", f"node:{i}", 1) for i in ids])
            self.assertEqual(len(fs.findings("refuted", [f"node:{i}" for i in ids])), 1500)

    def test_sqldump6_round_trip_has_zero_json_columns(self) -> None:
        rows = _sample_rows()
        rows_map = {t: list(rows.table(t)) for t in ("source", "node", "edge", "evidence", "chunk")}
        nxt = 1
        uids_map: dict[str, list[int]] = {}
        for t in rows_map:
            uids_map[t] = list(range(nxt, nxt + len(rows_map[t])))
            nxt += len(rows_map[t])
        files = sqldump6.encode_tables(rows_map, uids_map)
        self.assertIn("node_function", files)
        self.assertIn("edge_uses_value", files)
        self.assertIn("source_setting", files)
        self.assertIn("evidence_locator", files)
        self.assertIn("chunk_locator", files)
        for name, data in files.items():
            text = data.decode("utf-8")
            self.assertNotIn("_json", text, f"{name} must not contain *_json column")
        parsed, errors = sqldump6.parse_files(files, strict=True, uids={})
        self.assertEqual(errors, [])
        by_id = {r["id"]: json.loads(r["attrs_json"]) for r in parsed["node"]}
        self.assertEqual(by_id["fn.app/a.py::run"]["language"], "python")
        self.assertEqual(by_id["tbl.main.public.orders"]["incomplete"], True)
        self.assertEqual(json.loads(parsed["edge"][0]["attrs_json"])["if_empty"], "fail")
        self.assertEqual(json.loads(parsed["source"][0]["settings_json"])["tags"], ["a", "b"])

    def test_look_batches_and_times_exceed_chunk_size(self) -> None:
        from gungye_wiki.adapters.store.look import _where_batches

        ids = {f"fn.{i}" for i in range(650)}
        batches = _where_batches({"id": ids})
        self.assertEqual(len(batches), 2)
        self.assertEqual(sum(len(b["id"]) for b in batches), 650)

        with_none = _where_batches({"id": ids | {None}})
        self.assertEqual(len(with_none), 3)
        self.assertEqual(with_none[-1]["id"], [None])

    def test_members_of_filters_words_in_sql(self) -> None:
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        with tempfile.TemporaryDirectory() as tmp:
            store = SqliteStore(str(Path(tmp) / "kb.db"))
            nodes = [
                {
                    "id": "fn.app/a.py::alpha",
                    "type": "function",
                    "label": "alpha beta",
                    "summary": "gamma delta",
                    "attrs_json": json.dumps({"path": "a.py", "symbol": "alpha", "language": "python"}),
                    "origin": "extract",
                    "confidence": "tool-checked",
                }
            ]
            store.rebuild(Rows({"node": nodes}), pack, "fp-grp", groups={"g1": ["fn.app/a.py::alpha"]})
            res = store.members_of(["g1"], ["beta", "nonexistent"])
            self.assertIn("fn.app/a.py::alpha", res["g1"])
            _, matched = res["g1"]["fn.app/a.py::alpha"]
            self.assertEqual(matched, frozenset({"beta"}))

    def test_non_scalar_values_raise_type_error(self) -> None:
        from gungye_wiki.adapters.store.refused import _encode_val

        with self.assertRaises(TypeError):
            _encode_val(["nested"])
        with self.assertRaises(TypeError):
            _encode_val({"nested": 1})

        with tempfile.TemporaryDirectory() as tmp:
            cache = SqliteSourceCache(Path(tmp) / "cache")
            with self.assertRaises(TypeError):
                cache.put("k-bad", "a.md", "plain text", {"source": "app", "kind": "doc", "anchor_json": json.dumps({"tags": ["x"]})})

    def test_list_nodes_mixed_types_above_chunk_size(self) -> None:
        from gungye_wiki.adapters.store.filtered import Filtered
        from gungye_wiki.domain.filters import Page, Where

        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "kb.db"
            nodes = [
                {
                    "id": f"fn.app/m.py::f{i}",
                    "type": "function",
                    "label": f"f{i}",
                    "summary": "s",
                    "attrs_json": json.dumps({"path": "m.py", "symbol": f"f{i}", "language": "python"}),
                    "origin": "extract",
                    "confidence": "tool-checked",
                }
                for i in range(600)
            ]
            times = {"updated_at": {n["id"]: (i if i % 2 == 0 else f"2026-01-{(i % 28) + 1:02d}") for i, n in enumerate(nodes)}}
            store = SqliteStore(str(db_path))
            store.rebuild(Rows({"node": nodes}), pack, "fp-mixed", times=times)
            flt = Filtered(str(db_path))
            where = Where(ids=(tuple(n["id"] for n in nodes),))
            page = Page(by="updated_at", desc=False, limit=10)
            got = flt.list_nodes(where, page)
            self.assertEqual(len(got), 11)
            self.assertEqual(got[0], "fn.app/m.py::f0")

    def test_sqldump6_refuses_legacy_json_columns(self) -> None:
        legacy = (
            'INSERT INTO "node" ("id", "type", "label", "summary", "attrs_json", "origin", "confidence", "uid") '
            "VALUES ('fn.a', 'function', 'a', 's', '{}', 'extract', 'tool-checked', '0000000000001');\n"
        ).encode("utf-8")
        _, errors = sqldump6.parse_files({"node": legacy}, strict=False)
        self.assertTrue(any("unexpected columns" in e for e in errors), errors)

    def test_hashed_subtype_names_and_quoted_attributes(self) -> None:
        from dataclasses import replace

        from gungye_wiki.adapters.store.subtypes import node_subtype_table
        from gungye_wiki.domain.pack_schema import FieldSpec, NodeTypeSpec, RelSpec

        base_pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        fields = {
            'a"b': FieldSpec(name='a"b', field_type="text", required=False),
            'flag"1': FieldSpec(name='flag"1', field_type="bool", required=False),
            'day"1': FieldSpec(name='day"1', field_type="date", required=False),
            "Order": FieldSpec(name="Order", field_type="text", required=False),
            "order": FieldSpec(name="order", field_type="text", required=False),
        }
        names = ("ext.item", "ext_item", "api-endpoint", "화면", "Order", "order")
        pack = replace(
            base_pack,
            name="custom-names",
            node_types={n: NodeTypeSpec(key=n, label_ko=n, fields=fields) for n in names},
            rels={
                "calls.v2": RelSpec(key="calls.v2", label_ko="v2", src=names, dst=names, fields={'x"y': FieldSpec('x"y', "text", False)}),
                "calls_v2": RelSpec(key="calls_v2", label_ko="v2u", src=names, dst=names, fields={'x"y': FieldSpec('x"y', "text", False)}),
                "연결": RelSpec(key="연결", label_ko="연결", src=names, dst=names, fields={'x"y': FieldSpec('x"y', "text", False)}),
            },
            evidence_kinds={},
            concept_rels=(),
            raw_fingerprint="custom-names-v1",
        )
        tables = {node_subtype_table(n) for n in names}
        self.assertEqual(len(tables), len(names))

        nodes = [
            {
                "id": f"n.{i}",
                "type": n,
                "label": n,
                "summary": "s",
                "attrs_json": json.dumps({'a"b': f"v{i}", 'flag"1': True, 'day"1': "2026-12-27", "Order": "U", "order": "L"}),
                "origin": "extract",
                "confidence": "tool-checked",
            }
            for i, n in enumerate(names)
        ]
        edges = [
            {
                "src": "n.0",
                "rel": r,
                "dst": "n.1",
                "origin": "extract",
                "confidence": "tool-checked",
                "attrs_json": json.dumps({'x"y': f"e-{r}"}),
            }
            for r in ("calls.v2", "calls_v2", "연결")
        ]
        rows = Rows({"node": nodes, "edge": edges})
        with tempfile.TemporaryDirectory() as tmp:
            store = SqliteStore(str(Path(tmp) / "kb.db"))
            store.rebuild(rows, pack, "fp-custom")
            got_nodes = {r["id"]: json.loads(r["attrs_json"]) for r in store.by_id("node", [n["id"] for n in nodes])}
            for i in range(len(names)):
                self.assertEqual(got_nodes[f"n.{i}"], {'a"b': f"v{i}", 'flag"1': True, 'day"1': "2026-12-27", "Order": "U", "order": "L"})

        uids_map = {"node": list(range(1, len(nodes) + 1)), "edge": list(range(101, 101 + len(edges)))}
        files = sqldump6.encode_tables({"node": nodes, "edge": edges}, uids_map)
        parsed, errors = sqldump6.parse_files(files, strict=True, uids={})
        self.assertEqual(errors, [])
        self.assertEqual(len(parsed["node"]), len(nodes))
        self.assertEqual(len(parsed["edge"]), len(edges))
        for i in range(len(names)):
            self.assertEqual(json.loads(parsed["node"][i]["attrs_json"])['a"b'], f"v{i}")

    def test_sqldump6_deleted_lines_none_omits_deletion_files(self) -> None:
        rows = _sample_rows()
        rows_map = {t: list(rows.table(t)) for t in ("source", "node", "edge", "evidence", "chunk")}
        uids_map = {t: list(range(1, len(rows_map[t]) + 1)) for t in rows_map}
        files = sqldump6.encode_tables(rows_map, uids_map, deleted_lines=None)
        for name in files:
            self.assertFalse(name.startswith("deleted_row"), name)

    def test_sqldump6_child_uid_keying_and_strict_refusals(self) -> None:
        from gungye_wiki.domain import tsid
        from gungye_wiki.domain.model import DumpFormatError

        rows = _sample_rows()
        rows_map = {t: list(rows.table(t)) for t in ("source", "node", "edge", "evidence", "chunk")}
        uids_map = {
            "source": [1],
            "node": [2, 3, 4],
            "edge": [5],
            "evidence": [6],
            "chunk": [7],
        }
        files = sqldump6.encode_tables(rows_map, uids_map)
        self.assertIn(b'"source_uid"', files["source_setting"])
        self.assertIn(b'"node_uid"', files["node_function"])
        self.assertIn(b'"edge_uid"', files["edge_uses_value"])
        self.assertIn(b'"evidence_uid"', files["evidence_locator"])
        self.assertIn(b'"chunk_uid"', files["chunk_locator"])

        # Identical duplicate child line is reported as unsorted/duplicate without duplicating the node
        dup_files = {**files, "node_function": files["node_function"] + files["node_function"]}
        dup_parsed, dup_errors = sqldump6.parse_files(dup_files, strict=True, uids={})
        self.assertTrue(any("earlier line too" in e for e in dup_errors), dup_errors)
        self.assertEqual(len(dup_parsed["node"]), 3)

        # Conflicting duplicate child line (same node_uid, different path) is refused
        conflict_line = files["node_function"].replace(b"a.py", b"other.py")
        conflict_files = {**files, "node_function": files["node_function"] + conflict_line}
        with self.assertRaises(DumpFormatError):
            sqldump6.parse_files(conflict_files, strict=True, uids={})

        # Orphan child row refused (fn.app/a.py::run gets uid 3 after PK sort: fld., fn., tbl.)
        bad_uid = tsid.to_text(999).encode("utf-8")
        good_uid = tsid.to_text(3).encode("utf-8")
        orphan_files = {**files, "node_function": files["node_function"].replace(good_uid, bad_uid)}
        with self.assertRaises(DumpFormatError):
            sqldump6.parse_files(orphan_files, strict=True, uids={})

        # Missing required evidence_locator / chunk_anchor refused
        no_ev_loc = {k: v for k, v in files.items() if k != "evidence_locator"}
        with self.assertRaises(DumpFormatError):
            sqldump6.parse_files(no_ev_loc, strict=True, uids={})
        no_ch_anc = {k: v for k, v in files.items() if k != "chunk_anchor"}
        with self.assertRaises(DumpFormatError):
            sqldump6.parse_files(no_ch_anc, strict=True, uids={})

        # Two evidence rows sharing (row_key, seq) with distinct evidence_uid keep distinct locators/anchors
        ev_a = {
            "row_key": "node:fn.app/a.py::run",
            "seq": 1,
            "kind": "code",
            "source": "app",
            "locator_json": json.dumps({"path": "a.py", "line": 1, "line_end": 2}),
            "anchor_json": json.dumps({"sha256": "1" * 64}),
        }
        ev_b = {
            "row_key": "node:fn.app/a.py::run",
            "seq": 1,
            "kind": "code",
            "source": "app",
            "locator_json": json.dumps({"path": "b.py", "line": 10, "line_end": 12}),
            "anchor_json": json.dumps({"sha256": "2" * 64}),
        }
        merged_files = sqldump6.encode_tables({"evidence": [ev_a, ev_b]}, {"evidence": [10, 11]})
        parsed_m, errors_m = sqldump6.parse_files(merged_files, strict=True, apart=True)
        self.assertEqual(errors_m, [])
        paths = sorted(json.loads(r["locator_json"])["path"] for r in parsed_m["evidence"])
        shas = sorted(json.loads(r["anchor_json"])["sha256"] for r in parsed_m["evidence"])
        self.assertEqual(paths, ["a.py", "b.py"])
        self.assertEqual(shas, ["1" * 64, "2" * 64])

    def test_findings_9_to_16_regressions(self) -> None:
        from dataclasses import replace

        from gungye_wiki.adapters.store.subtypes import node_subtype_table
        from gungye_wiki.adapters.store.stored import passages_beside
        from gungye_wiki.adapters.store.texts import _put_beside
        from gungye_wiki.adapters.store.file_tables import RefusedRow, RefusedRowField
        from gungye_wiki.adapters.store.rows import Writing, add, make_tables
        from gungye_wiki.domain.faults import RowsRefused
        from gungye_wiki.domain.pack_schema import FieldSpec, NodeTypeSpec

        base_pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        # Finding 10: a and a_row never collide
        self.assertNotEqual(node_subtype_table("a"), node_subtype_table("a_row"))

        # Finding 9: float field keeps int 1 as int 1 (not 1.0)
        # Finding 11: list in locator stays a list after round-trip
        # Finding 14: unknown field reports specific message
        custom = replace(
            base_pack,
            node_types={
                **base_pack.node_types,
                "thing": NodeTypeSpec(key="thing", label_ko="t", fields={"f": FieldSpec("f", "float", False)}),
            },
            raw_fingerprint="findings-9-16",
        )
        rows = Rows({
            "source": [{"name": "app", "kind": "doc", "location": ".", "main_branch": "main", "settings_json": '{"nested":{"k":"v"}}'}],
            "node": [{"id": "t.1", "type": "thing", "label": "t", "summary": "s", "attrs_json": '{"f":1}', "origin": "agent", "confidence": "heuristic"}],
            "chunk": [{"chunk_id": "ch.1", "source": "app", "locator_json": '{"doc_id":"a.md","items":["x","y"]}', "anchor_json": '{"sha256":"abc"}', "parent_id": None, "text": "hello"}],
        })
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "store.db"
            store = SqliteStore(str(db_path))
            store.rebuild(rows, custom, "fp-9-16")
            got_node = store.by_id("node", ["t.1"])[0]
            self.assertIs(type(json.loads(got_node["attrs_json"])["f"]), int)
            self.assertEqual(json.loads(got_node["attrs_json"])["f"], 1)

            got_chunk = store.chunks(["ch.1"])[0]
            self.assertEqual(json.loads(got_chunk["locator_json"])["items"], ["x", "y"])

            # Finding 12: invalid val_type and missing parent_id refused by SQLite
            conn = sqlite3.connect(str(db_path))
            try:
                conn.execute("PRAGMA foreign_keys = ON")
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute("INSERT INTO chunk_locator_extra VALUES (1, 'bad', 'bogus', 'x', NULL, NULL)")
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute("INSERT INTO chunk_locator_extra VALUES (1, 'bad2', 'int', NULL, NULL, NULL)")
                with self.assertRaises(sqlite3.IntegrityError):
                    conn.execute("INSERT INTO source_setting VALUES (1, 99, 88, 'k', NULL, 'str', 'v', NULL, NULL)")
                # Finding 15: passages_beside plan does not SCAN chunk_row
                plan = conn.execute(
                    "EXPLAIN QUERY PLAN SELECT c.uid, c.chunk_id FROM chunk_locator cl "
                    "JOIN chunk_row c ON c.uid = cl.chunk_uid WHERE cl.doc_id IN ('a.md') AND c.source = 1"
                ).fetchall()
                plan_txt = " | ".join(str(r) for r in plan)
                self.assertNotIn("SCAN c", plan_txt, plan_txt)
                found_p = passages_beside(conn, [("app", "a.md")])
                self.assertEqual([r["chunk_id"] for r in found_p], ["ch.1"])
            finally:
                conn.close()

            # Finding 14: specific unknown field message
            bad_rows = Rows({"node": [{"id": "t.2", "type": "thing", "label": "t", "summary": "s", "attrs_json": '{"zz":1}', "origin": "agent", "confidence": "heuristic"}]})
            with self.assertRaises(RowsRefused) as ctx:
                SqliteStore(str(Path(tmp) / "bad.db")).rebuild(bad_rows, custom, "fp-bad")
            self.assertIn("unknown field", str(ctx.exception))
            self.assertIn("zz", str(ctx.exception))

            # Finding 11 in sqldump6 codec
            files6 = sqldump6.encode_tables({t: list(rows.table(t)) for t in ("source", "node", "chunk")}, {"source": [1], "node": [2], "chunk": [3]})
            p6, e6 = sqldump6.parse_files(files6, strict=True, uids={})
            self.assertEqual(e6, [])
            self.assertEqual(json.loads(p6["chunk"][0]["locator_json"])["items"], ["x", "y"])

            # Finding 13: _put_beside writes RefusedRowField cleanly
            rconn = sqlite3.connect(":memory:")
            try:
                rdb = Writing(rconn)
                make_tables(rdb, (RefusedRow, RefusedRowField))
                add(rdb, RefusedRow, [("chunk", "ch.r", 0, 10, "bad")])
                add(rdb, RefusedRowField, [
                    ("chunk", "ch.r", 0, "chunk_id", "str", "ch.r", None, None),
                    ("chunk", "ch.r", 0, "source", "str", "app", None, None),
                    ("chunk", "ch.r", 0, "text", "null", None, None, None),
                ])
                cnt = _put_beside(rdb, {"ch.r": "recovered text"})
                self.assertEqual(cnt, 1)
                got_t = rconn.execute("SELECT val_type, val_text FROM refused_row_field WHERE row_key = 'ch.r' AND field = 'text'").fetchone()
                self.assertEqual(got_t, ("str", "recovered text"))
            finally:
                rconn.close()

    def test_finding_18_committed_conflict_free_merge_both_sides(self) -> None:
        import contextlib
        import io
        import os
        import subprocess
        from unittest import mock

        from scripts import add_source, build, check, delete as delete_cmd, init, migrate, record, restore as restore_cmd, update as update_cmd

        def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "t@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "t@example.com",
            }
            return subprocess.run(
                ["git", "-C", str(cwd), *args],
                check=check,
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
            )

        def call(mod: object, *args: str) -> tuple[int, str]:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                try:
                    code = mod.main(list(args))  # type: ignore[attr-defined]
                except SystemExit as exc:
                    code = int(exc.code or 0)
            return code, buf.getvalue()

        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp).resolve()
            env_patch = {
                "HOME": str(top / "home"),
                "USERPROFILE": str(top / "home"),
                "GUNGYE_WIKI_CONFIG_DIR": str(top / "cfg"),
                "GUNGYE_WIKI_CACHE_DIR": str(top / "cache"),
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_NOSYSTEM": "1",
            }
            (top / "home").mkdir()
            with mock.patch.dict(os.environ, env_patch):
                # Node case: Branch A adds first attr (creates node_thing.sql), Branch B deletes opt.e
                for side in ("ours", "theirs"):
                    work = top / f"work-{side}"
                    pack_dir = work / "pack"
                    _write_mini_pack(
                        pack_dir,
                        name="mini",
                        types_toml=(
                            'concept_rels = []\n\n'
                            '[types.thing]\nlabel_ko = "t"\nfields = { opt = "text?" }\n'
                        ),
                    )
                    self.assertEqual(call(init, "--pack", str(pack_dir), "--kb", str(work))[0], 0)
                    docs = work / "docs"
                    docs.mkdir()
                    (docs / "doc.md").write_text("# Intro\nHello\n", encoding="utf-8")
                    git(work, "init", "-b", "main")
                    git(work, "add", ".")
                    git(work, "commit", "-m", "init")
                    c_s, o_s = call(add_source, "src", str(docs), "--kind", "doc", "--kb", str(work))
                    self.assertEqual(c_s, 0, o_s)
                    c_u, o_u = call(update_cmd, "--kb", str(work))
                    self.assertEqual(c_u, 0, o_u)
                    code, out = call(
                        record, "node", "--kb", str(work), "--evidence", "src:doc.md:Intro",
                        "--alone", "test node", "--say", "alpha setting", "--ask", "which item stores the optional alpha setting",
                        "--json", json.dumps({
                            "id": "opt.e", "type": "thing", "label": "opte", "summary": "stores the optional alpha setting",
                            "origin": "owner", "confidence": "heuristic", "attrs_json": "{}",
                        }),
                    )
                    self.assertEqual(code, 0, out)
                    code, out = call(
                        record, "node", "--kb", str(work), "--evidence", "src:doc.md:Intro",
                        "--alone", "test node", "--say", "retained baseline", "--ask", "which item holds the retained baseline record",
                        "--json", json.dumps({
                            "id": "thing.keep", "type": "thing", "label": "keep", "summary": "holds the retained baseline record",
                            "origin": "owner", "confidence": "heuristic", "attrs_json": "{}",
                        }),
                    )
                    self.assertEqual(code, 0, out)
                    git(work, "add", ".")
                    git(work, "commit", "-m", "base")

                    git(work, "checkout", "-b", "add-attr")
                    code, out = call(
                        record, "node", "--kb", str(work), "--evidence", "src:doc.md:Intro",
                        "--json", json.dumps({
                            "id": "opt.e", "type": "thing", "label": "opte", "summary": "stores the optional alpha setting",
                            "origin": "owner", "confidence": "heuristic", "attrs_json": '{"opt":"v1"}',
                        }),
                    )
                    self.assertEqual(code, 0, out)
                    git(work, "add", "dumps")
                    git(work, "commit", "-m", "add attr")

                    git(work, "checkout", "main")
                    code, out = call(delete_cmd, "node:opt.e", "--reason", "B", "--apply", "--kb", str(work))
                    self.assertEqual(code, 0, out)
                    git(work, "add", "dumps")
                    git(work, "commit", "-m", "delete opt.e")

                    # Since detail_sha lives on node.sql, adding node_thing.sql on add-attr conflicts with deleting opt.e on main.
                    merged = git(work, "merge", "--no-edit", "add-attr", check=False)
                    if merged.returncode != 0:
                        stops = git(work, "diff", "--name-only", "--diff-filter=U").stdout.split()
                        self.assertIn("dumps/node.sql", stops)
                    else:
                        b_code, b_out = call(build, "--kb", str(work))
                        self.assertEqual(b_code, 0, b_out)
                        _, c_out = call(check, "--kb", str(work))
                        self.assertIn("stands beside the deletion of node:opt.e", c_out)

                    m_code, m_out = call(migrate, "--merge", "--kb", str(work))
                    self.assertEqual(m_code, 5, m_out)
                    self.assertIn("open: node:opt.e", m_out)

                    r_code, r_out = call(migrate, "--merge", "--take", f"node:opt.e={side}", "--apply", "--kb", str(work))
                    self.assertEqual(r_code, 0, r_out)
                    self.assertEqual(call(build, "--kb", str(work))[0], 0)
                    self.assertEqual(call(check, "--kb", str(work))[0], 0)
                    if side == "ours":
                        del_lines = [
                            ln for ln in (work / "dumps" / "deleted_row.sql").read_text(encoding="utf-8").splitlines()
                            if "'node:opt.e'" in ln
                        ]
                        self.assertGreaterEqual(len(del_lines), 2, del_lines)
                    w_code, w_out = call(
                        record, "node", "--kb", str(work), "--evidence", "src:doc.md:Intro",
                        "--alone", "test node", "--say", "merge recovery", "--ask", "which item verifies writing after merge recovery",
                        "--json", json.dumps({
                            "id": "after.node", "type": "thing", "label": "afternode", "summary": "verifies writing after merge recovery",
                            "origin": "owner", "confidence": "heuristic", "attrs_json": "{}",
                        }),
                    )
                    self.assertEqual(w_code, 0, w_out)
                    if side == "ours":
                        rs_code, rs_out = call(restore_cmd, "node:opt.e", "--apply", "--kb", str(work))
                        self.assertEqual(rs_code, 0, rs_out)
                    else:
                        rs_code, rs_out = call(delete_cmd, "--list", "--kb", str(work))
                        self.assertEqual(rs_code, 0, rs_out)

                # Relation case: Branch A adds first attr on edge (a, tied, b), Branch B deletes that edge
                for side in ("ours", "theirs"):
                    work = top / f"rel-work-{side}"
                    rel_pack = work / "pack"
                    _write_mini_pack(
                        rel_pack,
                        name="mini-rel",
                        types_toml=(
                            'concept_rels = []\n\n'
                            '[types.thing]\nlabel_ko = "t"\nfields = { opt = "text?" }\n\n'
                            '[rels.tied]\nlabel_ko = "tied"\nsrc = ["thing"]\ndst = ["thing"]\nfields = { why = "text?" }\n'
                        ),
                    )
                    self.assertEqual(call(init, "--pack", str(rel_pack), "--kb", str(work))[0], 0)
                    rdocs = work / "docs"
                    rdocs.mkdir()
                    (rdocs / "doc.md").write_text("# Intro\nHello\n", encoding="utf-8")
                    git(work, "init", "-b", "main")
                    git(work, "add", ".")
                    git(work, "commit", "-m", "init")
                    c_rs, o_rs = call(add_source, "src", str(rdocs), "--kind", "doc", "--kb", str(work))
                    self.assertEqual(c_rs, 0, o_rs)
                    c_ru, o_ru = call(update_cmd, "--kb", str(work))
                    self.assertEqual(c_ru, 0, o_ru)
                    for nid, phrase in (
                        ("a", "source endpoint for tied graph relation"),
                        ("b", "target endpoint for tied graph relation"),
                    ):
                        lbl = f"relnode_{nid}"
                        c, o = call(
                            record, "node", "--kb", str(work), "--evidence", "src:doc.md:Intro",
                            "--alone", "test node", "--say", phrase.split(" for ")[0], "--ask", f"which item is the {phrase}",
                            "--json", json.dumps({
                                "id": nid, "type": "thing", "label": lbl, "summary": phrase,
                                "origin": "owner", "confidence": "heuristic", "attrs_json": "{}",
                            }),
                        )
                        self.assertEqual(c, 0, o)
                    c, o = call(
                        record, "edge", "--kb", str(work), "--evidence", "src:doc.md:Intro",
                        "--json", json.dumps({
                            "src": "a", "rel": "tied", "dst": "b",
                            "origin": "owner", "confidence": "heuristic",
                        }),
                    )
                    self.assertEqual(c, 0, o)
                    git(work, "add", ".")
                    git(work, "commit", "-m", "base")

                    git(work, "checkout", "-b", "add-edge-attr")
                    c, o = call(
                        record, "edge", "--kb", str(work), "--evidence", "src:doc.md:Intro",
                        "--json", json.dumps({
                            "src": "a", "rel": "tied", "dst": "b",
                            "origin": "owner", "confidence": "heuristic", "attrs_json": '{"why":"x"}',
                        }),
                    )
                    self.assertEqual(c, 0, o)
                    git(work, "add", "dumps")
                    git(work, "commit", "-m", "edge attr")

                    git(work, "checkout", "main")
                    c, o = call(delete_cmd, "edge:a|tied|b", "--reason", "B", "--apply", "--kb", str(work))
                    self.assertEqual(c, 0, o)
                    git(work, "add", "dumps")
                    git(work, "commit", "-m", "delete edge")

                    # Since detail_sha lives on edge.sql, adding edge_tied.sql on add-edge-attr conflicts with deleting the edge on main.
                    merged = git(work, "merge", "--no-edit", "add-edge-attr", check=False)
                    if merged.returncode != 0:
                        stops = git(work, "diff", "--name-only", "--diff-filter=U").stdout.split()
                        self.assertIn("dumps/edge.sql", stops)
                    else:
                        b_code, b_out = call(build, "--kb", str(work))
                        self.assertEqual(b_code, 0, b_out)
                        _, c_out = call(check, "--kb", str(work))
                        self.assertIn("stands beside the deletion of edge:a|tied|b", c_out)

                    m_code, m_out = call(migrate, "--merge", "--kb", str(work))
                    self.assertEqual(m_code, 5, m_out)
                    self.assertIn("open: edge:a|tied|b", m_out)

                    r_code, r_out = call(migrate, "--merge", "--take", f"edge:a|tied|b={side}", "--apply", "--kb", str(work))
                    self.assertEqual(r_code, 0, r_out)
                    self.assertEqual(call(build, "--kb", str(work))[0], 0)
                    self.assertEqual(call(check, "--kb", str(work))[0], 0)
                    w_code, w_out = call(
                        record, "node", "--kb", str(work), "--evidence", "src:doc.md:Intro",
                        "--alone", "test node", "--say", "relation merge", "--ask", "which item confirms relation merge stays writable",
                        "--json", json.dumps({
                            "id": "after.w", "type": "thing", "label": "afterw", "summary": "confirms relation merge stays writable",
                            "origin": "owner", "confidence": "heuristic", "attrs_json": "{}",
                        }),
                    )
                    self.assertEqual(w_code, 0, w_out)
                    if side == "ours":
                        rs_code, rs_out = call(restore_cmd, "edge:a|tied|b", "--apply", "--kb", str(work))
                        self.assertEqual(rs_code, 0, rs_out)

    def test_finding_6_stopped_merge_both_sides_write_and_restore(self) -> None:
        import contextlib
        import io
        import os
        import subprocess
        from unittest import mock

        from scripts import add_source, build, check, delete as delete_cmd, init, migrate, record, restore as restore_cmd, update as update_cmd

        def git(cwd: Path, *args: str, check_rc: bool = True) -> subprocess.CompletedProcess[str]:
            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "t@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "t@example.com",
            }
            return subprocess.run(
                ["git", "-C", str(cwd), *args],
                check=check_rc,
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
            )

        def call(mod: object, *args: str) -> tuple[int, str]:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                try:
                    code = mod.main(list(args))  # type: ignore[attr-defined]
                except SystemExit as exc:
                    code = int(exc.code or 0)
            return code, buf.getvalue()

        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp).resolve()
            env_patch = {
                "HOME": str(top / "home"),
                "USERPROFILE": str(top / "home"),
                "GUNGYE_WIKI_CONFIG_DIR": str(top / "cfg"),
                "GUNGYE_WIKI_CACHE_DIR": str(top / "cache"),
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_CONFIG_NOSYSTEM": "1",
            }
            (top / "home").mkdir()
            with mock.patch.dict(os.environ, env_patch):
                for side in ("ours", "theirs"):
                    work = top / f"f6-work-{side}"
                    pack_dir = work / "pack"
                    _write_mini_pack(
                        pack_dir,
                        name="mini",
                        types_toml=(
                            'concept_rels = []\n\n'
                            '[types.thing]\nlabel_ko = "t"\nfields = { opt = "text?" }\n'
                        ),
                    )
                    self.assertEqual(call(init, "--pack", str(pack_dir), "--kb", str(work))[0], 0)
                    docs = work / "docs"
                    docs.mkdir()
                    (docs / "doc.md").write_text("# Intro\nHello\n", encoding="utf-8")
                    git(work, "init", "-b", "main")
                    git(work, "add", ".")
                    git(work, "commit", "-m", "init")
                    c_s, o_s = call(add_source, "src", str(docs), "--kind", "doc", "--kb", str(work))
                    self.assertEqual(c_s, 0, o_s)
                    c_u, o_u = call(update_cmd, "--kb", str(work))
                    self.assertEqual(c_u, 0, o_u)
                    c, o = call(
                        record, "node", "--kb", str(work), "--evidence", "src:doc.md:Intro",
                        "--alone", "test node", "--say", "conflicted option", "--ask", "which item tracks the conflicted option value",
                        "--json", json.dumps({
                            "id": "thing.k", "type": "thing", "label": "thingk", "summary": "tracks the conflicted option value",
                            "origin": "owner", "confidence": "heuristic", "attrs_json": '{"opt":"v0"}',
                        }),
                    )
                    self.assertEqual(c, 0, o)
                    c, o = call(
                        record, "node", "--kb", str(work), "--evidence", "src:doc.md:Intro",
                        "--alone", "test node", "--say", "retained baseline", "--ask", "which item holds the retained baseline record",
                        "--json", json.dumps({
                            "id": "thing.keep", "type": "thing", "label": "keep", "summary": "holds the retained baseline record",
                            "origin": "owner", "confidence": "heuristic", "attrs_json": "{}",
                        }),
                    )
                    self.assertEqual(c, 0, o)
                    git(work, "add", ".")
                    git(work, "commit", "-m", "base")

                    git(work, "checkout", "-b", "edit-k")
                    c, o = call(
                        record, "node", "--kb", str(work), "--evidence", "src:doc.md:Intro",
                        "--json", json.dumps({
                            "id": "thing.k", "type": "thing", "label": "k2", "summary": "s",
                            "origin": "owner", "confidence": "heuristic", "attrs_json": '{"opt":"v1"}',
                        }),
                    )
                    self.assertEqual(c, 0, o)
                    git(work, "add", "dumps")
                    git(work, "commit", "-m", "edit k")

                    git(work, "checkout", "main")
                    c, o = call(delete_cmd, "node:thing.k", "--reason", "B", "--apply", "--kb", str(work))
                    self.assertEqual(c, 0, o)
                    git(work, "add", "dumps")
                    git(work, "commit", "-m", "delete k")

                    merged = git(work, "merge", "--no-edit", "edit-k", check_rc=False)
                    self.assertNotEqual(merged.returncode, 0, merged.stdout + merged.stderr)

                    m_code, m_out = call(migrate, "--merge", "--kb", str(work))
                    self.assertEqual(m_code, 5, m_out)
                    self.assertIn("open: node:thing.k", m_out)

                    r_code, r_out = call(migrate, "--merge", "--take", f"node:thing.k={side}", "--apply", "--kb", str(work))
                    self.assertEqual(r_code, 0, r_out)
                    self.assertEqual(call(build, "--kb", str(work))[0], 0)
                    c_code, c_out = call(check, "--kb", str(work))
                    self.assertEqual(c_code, 0, c_out)
                    w_code, w_out = call(
                        record, "node", "--kb", str(work), "--evidence", "src:doc.md:Intro",
                        "--alone", "test node", "--say", "stopped merge", "--ask", "which item checks writing after stopped merge",
                        "--json", json.dumps({
                            "id": "thing.other", "type": "thing", "label": "otherthing", "summary": "checks writing after stopped merge",
                            "origin": "owner", "confidence": "heuristic", "attrs_json": "{}",
                        }),
                    )
                    self.assertEqual(w_code, 0, w_out)
                    if side == "ours":
                        rs_code, rs_out = call(restore_cmd, "node:thing.k", "--apply", "--kb", str(work))
                        self.assertEqual(rs_code, 0, rs_out)
                    else:
                        self.assertTrue((work / "dumps" / "deleted_row.sql").exists())
                        rs_code, rs_out = call(delete_cmd, "--list", "--kb", str(work))
                        self.assertEqual(rs_code, 0, rs_out)

    def test_log_commands_parity_sqldump5_and_sqldump6(self) -> None:
        import contextlib
        import io
        import os
        from datetime import date
        from unittest import mock

        from gungye_wiki.adapters.ai_session import NAMES
        from scripts import init, log, peers

        class Terminal(io.StringIO):
            def isatty(self) -> bool:
                return True

        def call(mod: object, *args: str, typed: str | None = None) -> tuple[int, str]:
            buf = io.StringIO()
            given = io.StringIO() if typed is None else Terminal(typed)
            with mock.patch.object(sys, "stdin", given), contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                try:
                    code = mod.main(list(args))  # type: ignore[attr-defined]
                except SystemExit as exc:
                    code = int(exc.code or 0)
            return code, buf.getvalue()

        import sys

        outputs: dict[str, list[tuple[int, str]]] = {}
        for fmt in ("sqldump-5", "sqldump-6"):
            with tempfile.TemporaryDirectory() as tmp:
                top = Path(tmp).resolve()
                home = top / "home"
                home.mkdir()
                kb = top / "work"
                ids = iter(["aa01", "aa02", "aa03", "aa04", "aa05"])
                env_patch = {
                    "HOME": str(home),
                    "USERPROFILE": str(home),
                    "GUNGYE_WIKI_CONFIG_DIR": str(top / "cfg"),
                    "GUNGYE_WIKI_CACHE_DIR": str(top / "cache"),
                    "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1",
                }
                with (
                    mock.patch.dict(os.environ, env_patch),
                    mock.patch.object(init, "DEFAULT_FORMAT", fmt),
                    mock.patch.object(log, "new_line_id", lambda: next(ids)),
                    mock.patch.object(log, "_today", lambda _ctx: date(2026, 12, 14)),
                ):
                    for mark in NAMES:
                        os.environ.pop(mark, None)
                    c_init, o_init = call(init, "--pack", "work-log", "--kb", str(kb), "--name", "work", "--visibility", "private")
                    self.assertEqual(c_init, 0, o_init)
                    self.assertEqual(call(peers, "add", str(kb))[0], 0)
                    seq: list[tuple[int, str]] = []
                    for cmd_args, typed in (
                        (("add", "done", "[shop] fixed refund bug", "--day", "2026-12-14", "--kb", str(kb)), None),
                        (("learn", "cache broke", "use cache-2", "--project", "shop", "--when", "changing cache", "--files", "a.py", "--kb", str(kb)), None),
                        (("index", "--kb", str(kb)), None),
                        (("confirm", "^aa01", "--kb", str(kb)), "aa01\n"),
                        (("ask", "refund", "--kb", str(kb)), None),
                        (("lessons", "--files", "a.py", "--kb", str(kb)), None),
                    ):
                        c, o = call(log, *cmd_args, typed=typed)
                        self.assertEqual(c, 0, f"{fmt} {cmd_args}: {o}")
                        import re

                        norm = re.sub(r"지문: `[0-9a-f]{12}`", "지문: `<FP>`", o.replace(str(kb), "<KB>"))
                        norm = re.sub(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?\+00:00", "<TS>", norm)
                        seq.append((c, norm))
                    outputs[fmt] = seq
        self.assertEqual(outputs["sqldump-6"], outputs["sqldump-5"])

    def test_s1_s3_hydrate_schema_once_and_reserved_names(self) -> None:
        from dataclasses import replace

        from gungye_wiki.adapters.store.subtypes import edge_subtype_table, hydrate, node_subtype_table
        from gungye_wiki.domain.pack_schema import FieldSpec, NodeTypeSpec, RelSpec, lint_pack

        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        rows = _sample_rows()
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "s1.db"
            store = SqliteStore(str(db_path))
            store.rebuild(rows, pack, "fp-s1")
            conn = sqlite3.connect(str(db_path))
            try:
                schema_calls: list[str] = []
                conn.set_trace_callback(lambda sql: schema_calls.append(sql) if "sqlite_schema" in sql else None)
                uid_rows = [(int(r[0]), {"id": r[1], "type": r[2]}) for r in conn.execute("SELECT uid, id, type FROM node").fetchall()]
                hydrate(conn, "node", uid_rows)
                self.assertEqual(len(schema_calls), 0, schema_calls)
            finally:
                conn.close()

        reserved = (
            "fts_data", "fts_config", "fts_idx", "fts_docsize",
            "by_type", "by_label", "attr_by_val",
            "concept_row", "concept_by_concept", "fts_key_by_id",
            "attr_extra",
        )
        slugs = [node_subtype_table(name) for name in reserved]
        self.assertEqual(len(set(slugs)), len(reserved))
        for slug in slugs:
            self.assertTrue(slug.startswith("node_t_"), slug)
        self.assertTrue(edge_subtype_table("by_dst").startswith("edge_t_"))

        # Finding 21 end-to-end: rebuild + sqldump6 round-trip with store-reserved node/edge type names
        f21_names = ("fts_data", "by_type", "attr_by_val", "attr_extra")
        f21_pack = replace(
            pack,
            name="f21-reserved",
            node_types={n: NodeTypeSpec(key=n, label_ko=n, fields={"note": FieldSpec("note", "text", False)}) for n in f21_names},
            rels={"by_dst": RelSpec(key="by_dst", label_ko="by_dst", src=f21_names, dst=f21_names, fields={"why": FieldSpec("why", "text", False)})},
            evidence_kinds={},
            concept_rels=(),
            raw_fingerprint="f21-reserved-v1",
        )
        f21_nodes = [
            {
                "id": f"r.{i}",
                "type": n,
                "label": n,
                "summary": "s",
                "attrs_json": json.dumps({"note": f"v-{n}"}),
                "origin": "owner",
                "confidence": "confirmed",
            }
            for i, n in enumerate(f21_names)
        ]
        f21_edges = [
            {
                "src": "r.0",
                "rel": "by_dst",
                "dst": "r.1",
                "origin": "owner",
                "confidence": "confirmed",
                "attrs_json": json.dumps({"why": "ok"}),
            }
        ]
        with tempfile.TemporaryDirectory() as tmp:
            f21_db = Path(tmp) / "f21.db"
            f21_store = SqliteStore(str(f21_db))
            f21_store.rebuild(Rows({"node": f21_nodes, "edge": f21_edges}), f21_pack, "fp-f21")
            got = {r["id"]: json.loads(r["attrs_json"])["note"] for r in f21_store.by_id("node", [n["id"] for n in f21_nodes])}
            self.assertEqual(got, {f"r.{i}": f"v-{n}" for i, n in enumerate(f21_names)})
        f21_files = sqldump6.encode_tables({"node": f21_nodes, "edge": f21_edges}, {"node": [1, 2, 3, 4], "edge": [5]})
        f21_parsed, f21_errs = sqldump6.parse_files(f21_files, strict=True, uids={})
        self.assertEqual(f21_errs, [])
        self.assertEqual(len(f21_parsed["node"]), 4)
        self.assertEqual(len(f21_parsed["edge"]), 1)

        for bad_name in ("", "a\nb", "a\rb", "a\x00b"):
            bad_pack = replace(
                pack,
                node_types={
                    **pack.node_types,
                    "bad": NodeTypeSpec(key="bad", label_ko="bad", fields={bad_name: FieldSpec(bad_name, "text", False)}),
                },
            )
            errs = lint_pack(bad_pack)
            self.assertTrue(errs, f"expected lint_pack error for {bad_name!r}")

    def test_sqldump6_reserved_slugs_cover_store_schema(self) -> None:
        from gungye_wiki.adapters.store.built_tables import (
            BUILT,
            VOCAB_CHILDREN,
            VOCAB_EVIDENCE_TYPE,
            VOCAB_REL_PAIR,
            VOCABULARIES,
        )
        from gungye_wiki.adapters.store.file_tables import FILE_TABLES
        from gungye_wiki.adapters.store.models import STORED
        from gungye_wiki.adapters.store.rows import Writing, make_tables
        from gungye_wiki.adapters.store.subtypes import detail_models
        from gungye_wiki.adapters.store.tables import CORE_RULES

        conn = sqlite3.connect(":memory:")
        try:
            make_tables(
                Writing(conn),
                (*STORED, *VOCABULARIES.values(), *VOCAB_CHILDREN, VOCAB_EVIDENCE_TYPE, VOCAB_REL_PAIR, *BUILT, *FILE_TABLES, *detail_models()),
            )
            for stmt in CORE_RULES:
                conn.execute(stmt)
            names = {str(r[0]) for r in conn.execute("SELECT name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'").fetchall()}
        finally:
            conn.close()
        names.update(("node_attr_extra", "edge_attr_extra", "node_fts_content"))
        node_missing: set[str] = set()
        edge_missing: set[str] = set()
        for name in names:
            if name.startswith("node_"):
                suf = name.removeprefix("node_")
                for cand in (suf, suf.removesuffix("_row")) if suf.endswith("_row") else (suf,):
                    if cand not in sqldump6.RESERVED_NODE_SLUGS:
                        node_missing.add(cand)
            elif name.startswith("edge_"):
                suf = name.removeprefix("edge_")
                for cand in (suf, suf.removesuffix("_row")) if suf.endswith("_row") else (suf,):
                    if cand not in sqldump6.RESERVED_EDGE_SLUGS:
                        edge_missing.add(cand)
        self.assertEqual(
            (sorted(node_missing), sorted(edge_missing)),
            ([], []),
            "give the new table a name that does not begin with node_ or edge_; the list of sqldump-6 does not change after 0.9.0",
        )

    def test_migrate_all_old_formats_to_sqldump6(self) -> None:
        import contextlib
        import io
        import os
        import shutil
        import subprocess
        import tomllib
        from unittest import mock

        from gungye_wiki.adapters.codec.sqldump import _encoded
        from gungye_wiki.domain import tsid
        from gungye_wiki.domain.model import TABLE_ORDER, TABLE_SPECS, local_columns
        from gungye_wiki.domain.row_time import with_merge_attributes
        from gungye_wiki.domain.row_uids import COLUMN as UID
        from scripts import add_source, build, check, init, migrate, record, update as update_cmd

        def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
            env = {
                **os.environ,
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "t@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "t@example.com",
            }
            return subprocess.run(
                ["git", "-C", str(cwd), *args],
                check=check,
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
            )

        def call(mod: object, *args: str) -> tuple[int, str]:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                try:
                    code = mod.main(list(args))  # type: ignore[attr-defined]
                except SystemExit as exc:
                    code = int(exc.code or 0)
            return code, buf.getvalue()

        for old_fmt in ("sqldump-2", "sqldump-3", "sqldump-4", "sqldump-5"):
            with self.subTest(old_fmt=old_fmt), tempfile.TemporaryDirectory() as tmp:
                top = Path(tmp).resolve()
                (top / "home").mkdir()
                seed_env = {
                    "HOME": str(top / "home"),
                    "USERPROFILE": str(top / "home"),
                    "GUNGYE_WIKI_CONFIG_DIR": str(top / "seed-cfg"),
                    "GUNGYE_WIKI_CACHE_DIR": str(top / "seed-cache"),
                    "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1",
                }
                # Build realistic rows in a separate seed folder so kb's cache has no prior row_time.sql stamp.
                seed = top / "seed"
                with mock.patch.dict(os.environ, seed_env):
                    pack_dir = seed / "pack"
                    _write_mini_pack(
                        pack_dir,
                        name="mini",
                        types_toml=(
                            'concept_rels = []\n\n'
                            '[types.thing]\nlabel_ko = "t"\nfields = { opt = "text?" }\n'
                        ),
                    )
                    self.assertEqual(call(init, "--pack", str(pack_dir), "--kb", str(seed))[0], 0)
                    seed_docs = seed / "docs"
                    seed_docs.mkdir()
                    (seed_docs / "doc.md").write_text("# Intro\nHello passage text\n", encoding="utf-8")
                    (seed / ".gitignore").write_text(".state/\nkb.db\nkb.db-*\n", encoding="utf-8")
                    git(seed, "init", "-b", "main")
                    git(seed, "add", ".")
                    git(seed, "commit", "-m", "init")
                    self.assertEqual(call(add_source, "src", str(seed_docs), "--kind", "doc", "--kb", str(seed))[0], 0)
                    self.assertEqual(call(update_cmd, "--kb", str(seed))[0], 0)
                    c_rec, o_rec = call(
                        record, "node", "--kb", str(seed), "--evidence", "src:doc.md:Intro",
                        "--alone", "test node", "--say", "sample migration", "--ask", "which item is the sample migration record",
                        "--json", json.dumps({
                            "id": "thing.a", "type": "thing", "label": "A", "summary": "Alpha sample migration record",
                            "origin": "owner", "confidence": "heuristic", "attrs_json": '{"opt":"x"}',
                        }),
                    )
                    self.assertEqual(c_rec, 0, o_rec)
                    self.assertEqual(call(build, "--kb", str(seed))[0], 0)
                    loaded = SqliteStore(str(seed / "kb.db")).load_all()
                    chunk_rows = loaded.table("chunk")
                    self.assertTrue(chunk_rows, "expected chunk rows from update")
                    orig_text = str(chunk_rows[0]["text"])

                env_patch = {
                    "HOME": str(top / "home"),
                    "USERPROFILE": str(top / "home"),
                    "GUNGYE_WIKI_CONFIG_DIR": str(top / "cfg"),
                    "GUNGYE_WIKI_CACHE_DIR": str(top / "cache"),
                    "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1",
                }
                with mock.patch.dict(os.environ, env_patch):
                    # Leave a pre-existing database and .state/ in place to match a real upgrade.
                    kb = top / "kb"
                    dumps = kb / "dumps"
                    dumps.mkdir(parents=True)
                    shutil.copytree(seed / "pack", kb / "pack")
                    shutil.copytree(seed / "docs", kb / "docs")
                    shutil.copyfile(seed / "kb.db", kb / "kb.db")
                    (kb / ".state").mkdir(exist_ok=True)
                    (kb / ".gitignore").write_text(".state/\nkb.db\nkb.db-*\n", encoding="utf-8")
                    (kb / "kb.toml").write_text(
                        f'pack = "pack"\ncodec = "{old_fmt}"\nstore = "sqlite"\ncache = "sqlite-cache"\n',
                        encoding="utf-8",
                    )
                    (dumps / ".gitattributes").write_text(with_merge_attributes("", old_fmt), encoding="utf-8")
                    numbered = old_fmt in ("sqldump-4", "sqldump-5")
                    nxt = 1
                    for tbl in TABLE_ORDER:
                        if tbl == "former_name" and old_fmt in ("sqldump-2", "sqldump-3"):
                            continue
                        cols = tuple(c for c in TABLE_SPECS[tbl][0] if c not in local_columns(old_fmt, tbl))
                        if numbered:
                            cols = (*cols, UID)
                        rows_t = []
                        for r in loaded.table(tbl):
                            item = {k: v for k, v in r.items() if k in cols}
                            if tbl == "source" and Path(str(item.get("location") or "")).resolve() == (seed / "docs").resolve():
                                item["location"] = str(kb / "docs")
                            if numbered:
                                item[UID] = tsid.to_text(nxt)
                                nxt += 1
                            rows_t.append(item)
                        content = "".join(f"{ln}\n" for ln in _encoded(tbl, cols, rows_t)).encode("utf-8")
                        (dumps / f"{tbl}.sql").write_bytes(content)
                    git(kb, "init", "-b", "main")
                    git(kb, "add", "-A")
                    git(kb, "commit", "-m", f"wiki {old_fmt}")

                    m_code, m_out = call(migrate, "--format", "--kb", str(kb))
                    self.assertEqual(m_code, 0, m_out)
                    cfg = tomllib.loads((kb / "kb.toml").read_text(encoding="utf-8"))
                    self.assertEqual(cfg["codec"], "sqldump-6")
                    self.assertNotIn("Hello passage text", (dumps / "chunk.sql").read_text(encoding="utf-8"))
                    self.assertEqual(call(build, "--kb", str(kb))[0], 0, m_out)
                    c_code, c_out = call(check, "--kb", str(kb))
                    self.assertEqual(c_code, 0, c_out)
                    after_chunks = SqliteStore(str(kb / "kb.db")).chunks([str(chunk_rows[0]["chunk_id"])])
                    self.assertEqual(after_chunks[0]["text"], orig_text)


class TestChildAttrNormalization(unittest.TestCase):
    def test_function_signature_normalized_and_validated(self) -> None:
        from gungye_wiki.adapters.pack_toml import TomlPackLoader
        from gungye_wiki.adapters.store.sqlite_store import SqliteStore
        from gungye_wiki.domain import tsid
        from gungye_wiki.domain.model import DumpFormatError, canonical_json
        from gungye_wiki.domain.sqldump6_child_attrs import decode_signature, encode_signature

        pack = TomlPackLoader().load(str(Path(__file__).resolve().parents[1] / "packs" / "code-repo"))
        sig_obj = {
            "params": [
                {"name": "cents", "type": "int"},
                {"name": "opt", "type": "str", "optional": True},
                {"name": "args", "variadic": True},
                {"name": "kw", "keywords": True},
            ],
            "returns": "Decimal",
            "overloads": 2,
        }
        sig_json = canonical_json(sig_obj)
        sigs, params = encode_signature(sig_json)
        self.assertEqual(len(sigs), 3)
        self.assertEqual(len(params), 4)
        self.assertEqual(decode_signature(sigs, params), sig_json)

        # Unsupported keys are refused, never silently dropped.
        for bad in (
            canonical_json({"params": [], "extra": 1}),
            canonical_json({"params": [{"name": "x", "default": "0"}]}),
            canonical_json({"params": [{"name": "x", "optional": False}]}),
            canonical_json({"params": [], "overloads": 0}),
            canonical_json({"params": [], "returns": ""}),
            "[]",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    encode_signature(bad)

        # Full round-trip through sqldump-6 files AND SQLite store.
        fn_row = {
            "id": "fn.app/m.py::calc",
            "type": "function",
            "label": "calc",
            "summary": "calculates total",
            "origin": "extract",
            "confidence": "tool-checked",
            "attrs_json": canonical_json({"path": "m.py", "symbol": "calc", "language": "python", "signature": sig_json}),
        }
        fn_uid = tsid.from_key("node", [fn_row["id"]], 1)
        files = sqldump6.encode_tables({"node": [fn_row]}, {"node": [fn_uid]})
        self.assertIn("node_function_signature", files)
        self.assertIn("node_function_param", files)
        self.assertNotIn('"signature"', files["node_function"].decode("utf-8"))

        parsed, errs = sqldump6.parse_files(files, strict=True, uids={})
        self.assertEqual(errs, [])
        self.assertEqual(json.loads(parsed["node"][0]["attrs_json"])["signature"], sig_json)

        # Tampering child file triggers detail_sha refusal naming node.sql and child file:line.
        tampered = dict(files)
        tampered["node_function_param"] = tampered["node_function_param"].replace(b"'cents'", b"'tampered'")
        with self.assertRaisesRegex(DumpFormatError, r"node\.sql:1.*node_function_param\.sql:1"):
            sqldump6.parse_files(tampered, strict=True, uids={})

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            store = SqliteStore(str(db_path))
            rows = Rows({"node": [fn_row]})
            store.rebuild(rows, pack, "fp-sig", uids={("node", (fn_row["id"],)): fn_uid})
            with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
                sub_cols = [r[1] for r in conn.execute("PRAGMA table_info(node_function_row)").fetchall()]
                self.assertNotIn("signature", sub_cols)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM node_function_signature").fetchone()[0], 3)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM node_function_param").fetchone()[0], 4)
            loaded = store.load_all()
            self.assertEqual(json.loads(loaded.get("node", (fn_row["id"],))["attrs_json"])["signature"], sig_json)

    def test_gap_candidates_normalized_and_validated(self) -> None:
        from gungye_wiki.adapters.pack_toml import TomlPackLoader
        from gungye_wiki.adapters.store.sqlite_store import SqliteStore
        from gungye_wiki.domain import tsid
        from gungye_wiki.domain.model import DumpFormatError, canonical_json
        from gungye_wiki.domain.sqldump6_child_attrs import encode_gap_candidates

        pack = TomlPackLoader().load(str(Path(__file__).resolve().parents[1] / "packs" / "code-repo"))
        cands_json = canonical_json(["fn.a/x.py::one", "fn.b/y.py::two"])
        for bad in ("{}", "[]", '[1]', '"not-a-list"', ""):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    encode_gap_candidates(bad)

        gap_row = {
            "id": "gap.call.1",
            "type": "gap",
            "label": "gap 1",
            "summary": "ambiguous call",
            "origin": "extract",
            "confidence": "tool-checked",
            "attrs_json": canonical_json({"kind": "call", "rel": "calls", "reason": "ambiguous", "state": "open", "waits": 0, "tool": "map", "candidates": cands_json}),
        }
        gap_uid = tsid.from_key("node", [gap_row["id"]], 1)
        files = sqldump6.encode_tables({"node": [gap_row]}, {"node": [gap_uid]})
        self.assertIn("node_gap_candidate", files)
        self.assertNotIn('"candidates"', files["node_gap"].decode("utf-8"))

        parsed, errs = sqldump6.parse_files(files, strict=True, uids={})
        self.assertEqual(errs, [])
        self.assertEqual(json.loads(parsed["node"][0]["attrs_json"])["candidates"], cands_json)

        tampered = dict(files)
        tampered["node_gap_candidate"] = tampered["node_gap_candidate"].replace(b"two", b"evil")
        with self.assertRaisesRegex(DumpFormatError, r"node\.sql:1.*node_gap_candidate\.sql:2"):
            sqldump6.parse_files(tampered, strict=True, uids={})

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "gap.db"
            store = SqliteStore(str(db_path))
            store.rebuild(Rows({"node": [gap_row]}), pack, "fp-gap", uids={("node", (gap_row["id"],)): gap_uid})
            with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
                sub_cols = [r[1] for r in conn.execute("PRAGMA table_info(node_gap_row)").fetchall()]
                self.assertNotIn("candidates", sub_cols)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM node_gap_candidate").fetchone()[0], 2)
            loaded = store.load_all()
            self.assertEqual(json.loads(loaded.get("node", (gap_row["id"],))["attrs_json"])["candidates"], cands_json)

    def test_table_indexes_and_source_index_lists_normalized_with_legacy_fallback(self) -> None:
        from gungye_wiki.adapters.pack_toml import TomlPackLoader
        from gungye_wiki.adapters.store.sqlite_store import SqliteStore
        from gungye_wiki.adapters.store.subtypes import hydrate
        from gungye_wiki.domain import tsid
        from gungye_wiki.domain.model import DumpFormatError, canonical_json

        pack = TomlPackLoader().load(str(Path(__file__).resolve().parents[1] / "packs" / "code-repo"))
        idx_text = "primary(id,tenant_id); unique uq_email(email); index idx_expr(name,<expression>)"
        tbl_row = {
            "id": "table.main/app/users",
            "type": "table",
            "label": "users",
            "summary": "users table",
            "origin": "extract",
            "confidence": "tool-checked",
            "attrs_json": canonical_json({"database": "main", "schema": "app", "indexes": idx_text}),
        }
        legacy_tbl_row = {
            "id": "table.main/app/legacy",
            "type": "table",
            "label": "legacy",
            "summary": "legacy table",
            "origin": "extract",
            "confidence": "tool-checked",
            "attrs_json": canonical_json({"database": "main", "schema": "app", "indexes": "custom index note"}),
        }
        unacc = canonical_json({"a.py": 2, "b.py": 1})
        sidx_row = {
            "id": "index.shop",
            "type": "source_index",
            "label": "shop",
            "summary": "",
            "origin": "extract",
            "confidence": "tool-checked",
            "attrs_json": canonical_json({
                "source": "shop",
                "commit": "1" * 40,
                "tree": "2" * 40,
                "analyzers": "lsp.py@1.0 python@2",
                "coverage": "calls=full routes=partial",
                "inputs": "map=abc nested.calls=1",
                "methods": "calls=ast",
                "unaccounted": unacc,
            }),
        }
        legacy_sidx_row = {
            "id": "index.old",
            "type": "source_index",
            "label": "old",
            "summary": "",
            "origin": "extract",
            "confidence": "tool-checked",
            "attrs_json": canonical_json({
                "source": "old",
                "commit": "3" * 40,
                "tree": "4" * 40,
                "analyzers": "none",
                "coverage": "",
                "unaccounted": "not-json",
            }),
        }
        rows_in = [tbl_row, legacy_tbl_row, sidx_row, legacy_sidx_row]
        uids_in = [tsid.from_key("node", [r["id"]], 1) for r in rows_in]
        files = sqldump6.encode_tables({"node": rows_in}, {"node": uids_in})
        for cname in ("node_table_key", "node_table_key_column", "node_source_index_entry"):
            self.assertIn(cname, files)
        self.assertNotIn('"indexes"', files["node_table"].decode("utf-8"))
        for col in ("coverage", "inputs", "methods", "analyzers", "unaccounted"):
            self.assertNotIn(f'"{col}"', files["node_source_index"].decode("utf-8"))

        parsed, errs = sqldump6.parse_files(files, strict=True, uids={})
        self.assertEqual(errs, [])
        by_id = {r["id"]: json.loads(r["attrs_json"]) for r in parsed["node"]}
        self.assertEqual(by_id[tbl_row["id"]]["indexes"], idx_text)
        self.assertEqual(by_id[legacy_tbl_row["id"]]["indexes"], "custom index note")
        self.assertEqual(by_id[sidx_row["id"]]["analyzers"], "lsp.py@1.0 python@2")
        self.assertEqual(by_id[sidx_row["id"]]["coverage"], "calls=full routes=partial")
        self.assertEqual(by_id[sidx_row["id"]]["inputs"], "map=abc nested.calls=1")
        self.assertEqual(by_id[sidx_row["id"]]["methods"], "calls=ast")
        self.assertEqual(by_id[sidx_row["id"]]["unaccounted"], unacc)
        self.assertEqual(by_id[legacy_sidx_row["id"]]["analyzers"], "none")
        self.assertEqual(by_id[legacy_sidx_row["id"]]["coverage"], "")
        self.assertEqual(by_id[legacy_sidx_row["id"]]["unaccounted"], "not-json")

        for child_name, old_b, new_b in (
            ("node_table_key", b"'uq_email'", b"'uq_hack'"),
            ("node_table_key_column", b"'tenant_id'", b"'hacked'"),
            ("node_source_index_entry", b"'full'", b"'hack'"),
        ):
            with self.subTest(tampered=child_name):
                tampered = dict(files)
                tampered[child_name] = tampered[child_name].replace(old_b, new_b)
                with self.assertRaisesRegex(DumpFormatError, rf"node\.sql:\d+.*{child_name}\.sql:\d+"):
                    sqldump6.parse_files(tampered, strict=True, uids={})

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "idx.db"
            store = SqliteStore(str(db_path))
            uid_map = {("node", (r["id"],)): u for r, u in zip(rows_in, uids_in, strict=True)}
            store.rebuild(Rows({"node": rows_in}), pack, "fp-idx", uids=uid_map)
            with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
                self.assertNotIn("indexes", [r[1] for r in conn.execute("PRAGMA table_info(node_table_row)").fetchall()])
                sidx_cols = [r[1] for r in conn.execute("PRAGMA table_info(node_source_index_row)").fetchall()]
                for col in ("coverage", "inputs", "methods", "analyzers", "unaccounted"):
                    self.assertNotIn(col, sidx_cols)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM node_table_key").fetchone()[0], 4)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM node_table_key_column").fetchone()[0], 5)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM node_source_index_entry").fetchone()[0], 12)
            loaded = store.load_all()
            lby = {r["id"]: json.loads(r["attrs_json"]) for r in loaded.table("node")}
            self.assertEqual(lby[tbl_row["id"]]["indexes"], idx_text)
            self.assertEqual(lby[legacy_tbl_row["id"]]["indexes"], "custom index note")
            self.assertEqual(lby[sidx_row["id"]]["unaccounted"], unacc)
            self.assertEqual(lby[legacy_sidx_row["id"]]["analyzers"], "none")
            self.assertEqual(lby[legacy_sidx_row["id"]]["coverage"], "")
            self.assertEqual(lby[legacy_sidx_row["id"]]["unaccounted"], "not-json")

            # Verify vocab_node_type / vocab_node_field are read ONCE per opened connection.
            vocab_hits: list[str] = []
            with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
                conn.set_trace_callback(lambda q: vocab_hits.append(q) if "vocab_node_" in q else None)
                hydrate(conn, "node", [(uids_in[0], dict(tbl_row)), (uids_in[2], dict(sidx_row))])
                hydrate(conn, "node", [(uids_in[0], dict(tbl_row)), (uids_in[2], dict(sidx_row))])
            self.assertEqual(len(vocab_hits), 2, vocab_hits)

    def test_odd_values_round_trip_in_reader_order_byte_for_byte(self) -> None:
        from gungye_wiki.domain import tsid
        from gungye_wiki.domain.model import canonical_json
        from gungye_wiki.domain.removal import Content
        from gungye_wiki.domain.row_uids import COLUMN as UID

        src = {
            "name": "s", "kind": "code", "location": "https://example.com/s", "main_branch": "main",
            "settings_json": canonical_json({"zeta": [1, {"b": True, "a": None}], "alpha": "o'brien\nline2"}),
        }
        node_sidx = {
            "id": "index.s", "type": "source_index", "label": "s", "summary": "", "origin": "extract", "confidence": "tool-checked",
            "attrs_json": canonical_json({
                "source": "s", "commit": "1" * 40, "tree": "2" * 40,
                "analyzers": "lsp.py@1.0 py@2", "coverage": "calls=full", "inputs": "map=x", "methods": "calls=ast",
                "unaccounted": canonical_json({"a.py": 1}),
            }),
        }
        ev_1 = {
            "row_key": "node:index.s", "seq": 1, "kind": "code", "source": "s",
            "locator_json": canonical_json({"line": None, "author": "x"}),
            "anchor_json": canonical_json({"sha256": 123, "alpha": None, "note": "a\"b"}),
        }
        ev_2 = {
            "row_key": "node:index.s", "seq": 2, "kind": "code", "source": "s",
            "locator_json": canonical_json({"doc_id": 5, "line": "1"}),
            "anchor_json": canonical_json({"commit": False, "aa": [1, 2]}),
        }
        del_uid = tsid.to_text(tsid.from_key("node", ["gone"], 1))
        item_uid = tsid.to_text(tsid.from_key("node", ["gone"], 2))
        del_line = {
            "row_key": "node:gone", "n": 1, "deleted_at": "2026-12-01T00:00:00+00:00", "reason": "r",
            "restored_at": None, "purged_at": None, "row_uid": item_uid, "moves": "[]",
            "content": Content(
                rows={"node": [{"id": "gone", "type": "module", "label": "g", "summary": "s", "origin": "owner", "confidence": "heuristic", "attrs_json": canonical_json({"path": "a.py", "zeta": 1})}]},
                uids={"node:gone": {"row": item_uid}},
            ).to_json(),
            UID: del_uid,
        }
        rows_by_t = {"source": [src], "node": [node_sidx], "evidence": [ev_1, ev_2]}
        uids_by_t = {
            "source": [tsid.from_key("source", ["s"], 1)],
            "node": [tsid.from_key("node", ["index.s"], 1)],
            "evidence": [tsid.from_key("evidence", ["node:index.s", "1"], 1), tsid.from_key("evidence", ["node:index.s", "2"], 1)],
        }
        first = sqldump6.encode_tables(rows_by_t, uids_by_t, deleted_lines=[del_line])
        parsed_uids: dict[str, list[int]] = {}
        parsed, errs = sqldump6.parse_files(first, strict=True, uids=parsed_uids)
        self.assertEqual(errs, [], errs)
        second = sqldump6.encode_tables(
            {t: parsed.get(t, []) for t in ("source", "node", "evidence")},
            {t: parsed_uids.get(t, []) for t in ("source", "node", "evidence")},
            deleted_lines=parsed.get("deleted_row", []),
        )
        self.assertEqual(first, second)

    def test_alarm_list_and_object_attrs_and_empty_child_shapes_round_trip(self) -> None:
        from gungye_wiki.domain import tsid
        from gungye_wiki.domain.model import canonical_json

        shapes = {
            "list": [1, "a", None],
            "empty list": [],
            "object": {"b": 1, "a": {"c": None}},
            "empty object": {},
            "list of objects": [{"a": 1}, {}],
        }
        src_uid = tsid.from_key("source", ["s"], 1)
        src = {"name": "s", "kind": "doc", "location": "docs", "main_branch": None, "settings_json": "{}"}
        for name, val in shapes.items():
            with self.subTest(shape=name):
                n1 = {"id": "n1", "type": "module", "label": "n1", "summary": "s", "origin": "owner", "confidence": "heuristic", "attrs_json": canonical_json({"path": "a.py", "extra": val})}
                n2 = {"id": "n2", "type": "module", "label": "n2", "summary": "s", "origin": "owner", "confidence": "heuristic", "attrs_json": canonical_json({"path": "b.py"})}
                e1 = {"src": "n1", "rel": "imports", "dst": "n2", "origin": "owner", "confidence": "heuristic", "attrs_json": canonical_json({"extra": val})}
                files = sqldump6.encode_tables(
                    {"source": [src], "node": [n1, n2], "edge": [e1]},
                    {"source": [src_uid], "node": [tsid.from_key("node", ["n1"], 1), tsid.from_key("node", ["n2"], 1)], "edge": [tsid.from_key("edge", ["n1", "imports", "n2"], 1)]},
                )
                parsed, errs = sqldump6.parse_files(files, strict=True, uids={})
                self.assertEqual(errs, [], errs)
                got_n1 = next(r for r in parsed["node"] if r["id"] == "n1")
                self.assertEqual(json.loads(got_n1["attrs_json"])["extra"], val)
                self.assertEqual(json.loads(parsed["edge"][0]["attrs_json"])["extra"], val)

        # Empty normalized child shapes round-trip cleanly.
        empty_fn = {"id": "fn.e", "type": "function", "label": "e", "summary": "s", "origin": "extract", "confidence": "tool-checked",
                    "attrs_json": canonical_json({"path": "a.py", "symbol": "e", "signature": canonical_json({"params": []})})}
        empty_tbl = {"id": "table.e", "type": "table", "label": "e", "summary": "s", "origin": "extract", "confidence": "tool-checked",
                     "attrs_json": canonical_json({"database": "db", "schema": "sc", "indexes": ""})}
        empty_sidx = {"id": "index.e", "type": "source_index", "label": "e", "summary": "", "origin": "extract", "confidence": "tool-checked",
                      "attrs_json": canonical_json({"source": "s", "commit": "1" * 40, "tree": "2" * 40, "analyzers": "", "coverage": "", "unaccounted": "{}"})}
        empty_rows = [empty_fn, empty_tbl, empty_sidx]
        empty_files = sqldump6.encode_tables(
            {"node": empty_rows},
            {"node": [tsid.from_key("node", [r["id"]], 1) for r in empty_rows]},
        )
        parsed_e, errs_e = sqldump6.parse_files(empty_files, strict=True, uids={})
        self.assertEqual(errs_e, [], errs_e)
        by_id = {r["id"]: json.loads(r["attrs_json"]) for r in parsed_e["node"]}
        self.assertEqual(json.loads(by_id["fn.e"]["signature"]), {"params": []})
        self.assertEqual(by_id["table.e"]["indexes"], "")
        self.assertEqual(by_id["index.e"]["coverage"], "")
        self.assertEqual(by_id["index.e"]["unaccounted"], "{}")

    def test_build_plain_pack_refusal_has_no_merge_hint(self) -> None:
        from gungye_wiki.adapters.store.made_anew import merge_hint_for

        self.assertEqual(merge_hint_for("unknown field 'foo' for node type 'module'", "sqldump-6", "'/kb'"), "")
        self.assertEqual(merge_hint_for("wrong type for field 'path'", "sqldump-6", "'/kb'"), "")
        self.assertIn("migrate.py --merge --kb '/kb'", merge_hint_for("missing required field 'path'", "sqldump-6", "'/kb'"))

    def test_sqldump6_table_parts_split_read_refuse_and_collapse(self) -> None:
        from unittest import mock

        from gungye_wiki.adapters.store.stamps import Stamp, blob_of
        from gungye_wiki.adapters.store.unit import _layout_v6_files
        from gungye_wiki.domain import table_parts, tsid
        from gungye_wiki.domain.model import DumpFormatError, canonical_json

        nodes = [
            {
                "id": f"mod.{i:02d}",
                "type": "module",
                "label": f"Module {i:02d}",
                "summary": f"Summary text for module {i:02d}",
                "origin": "owner",
                "confidence": "heuristic",
                "attrs_json": canonical_json({"path": f"src/mod_{i:02d}.py", "language": "python"}),
            }
            for i in range(24)
        ]
        uids = [tsid.from_key("node", [r["id"]], 1) for r in nodes]
        emitted = sqldump6.encode_tables({"node": nodes}, {"node": uids})
        self.assertIn("node", emitted)
        self.assertIn("node_module", emitted)

        # Split core and subtype detail tables under a small LIMIT.
        with mock.patch.object(table_parts, "LIMIT", 400):
            laid = _layout_v6_files(emitted, {}, keep_deleted=True)
        part_files: dict[str, bytes] = {k.removesuffix(".sql"): v for k, v in laid.items() if v is not None}
        node_parts = sorted(k for k in part_files if k.startswith("node/"))
        mod_parts = sorted(k for k in part_files if k.startswith("node_module/"))
        self.assertIn(len(node_parts), (16, 256), node_parts)
        self.assertIn(len(mod_parts), (16, 256), mod_parts)
        self.assertNotIn("node", part_files)
        self.assertNotIn("node_module", part_files)

        # Read back identically in canonical order.
        parsed, errs = sqldump6.parse_files(part_files, strict=True, uids={})
        self.assertEqual(errs, [], errs)
        self.assertEqual([r["id"] for r in parsed["node"]], [r["id"] for r in nodes])
        self.assertEqual(parsed["node"], nodes)

        # Missing part is refused.
        missing = {k: v for k, v in part_files.items() if k != node_parts[0]}
        with self.assertRaisesRegex(DumpFormatError, "is not there"):
            sqldump6.parse_files(missing, strict=True, uids={})

        # Misplaced row inside another part is refused.
        src_part = next(k for k in node_parts if part_files[k])
        dst_part = next(k for k in node_parts if k != src_part)
        src_lines = part_files[src_part].decode("utf-8").splitlines(True)
        moved = dict(part_files)
        moved[src_part] = "".join(src_lines[1:]).encode("utf-8")
        moved[dst_part] = (moved[dst_part].decode("utf-8") + src_lines[0]).encode("utf-8")
        with self.assertRaisesRegex(DumpFormatError, "the row belongs in"):
            sqldump6.parse_files(moved, strict=True, uids={})

        # Collapsing back below LIMIT // 4 restores single files and removes parts.
        known = {name: Stamp(len(data), 0, 0, "0", blob_of(data), 0) for name, data in part_files.items()}
        collapsed = _layout_v6_files(emitted, known, keep_deleted=True)
        self.assertEqual(collapsed["node.sql"], emitted["node"])
        self.assertEqual(collapsed["node_module.sql"], emitted["node_module"])
        for pname in (*node_parts, *mod_parts):
            self.assertIsNone(collapsed[f"{pname}.sql"])

    def test_incremental_v6_write_skips_untouched_chunk_tables(self) -> None:
        from unittest import mock

        from gungye_wiki.adapters.store import unit as unit_mod
        from tests.living_codec import WikiCodec, read_rows

        with tempfile.TemporaryDirectory() as tmp:
            dumps = Path(tmp) / "kb" / "dumps"
            dumps.mkdir(parents=True)
            codec = WikiCodec()
            base = Rows({
                "source": [{"name": "s", "kind": "doc", "location": "docs", "main_branch": None, "settings_json": "{}"}],
                "node": [
                    {"id": "n1", "type": "module", "label": "N1", "summary": "first", "origin": "owner", "confidence": "heuristic", "attrs_json": '{"path":"a.py"}'},
                    {"id": "n2", "type": "module", "label": "N2", "summary": "second", "origin": "owner", "confidence": "heuristic", "attrs_json": '{"path":"b.py"}'},
                ],
                "edge": [{"src": "n1", "rel": "imports", "dst": "n2", "origin": "owner", "confidence": "heuristic", "attrs_json": "{}"}],
                "chunk": [{"chunk_id": "c1", "source": "s", "locator_json": '{"path":"a.md"}', "anchor_json": "{}", "parent_id": None, "text": "hello passage text"}],
            })
            self.assertEqual(list(codec.write(str(dumps), base) or ()), [])
            # One write settles build_info.same='written' so the next change takes the incremental alone=True path.
            with codec.change(str(dumps)) as warm:
                warm_row = warm.get("node", ("n1",))
                assert warm_row is not None
                warm.put("node", [{**warm_row, "summary": "warm summary"}])
                self.assertEqual(warm.keep(), ())

            traced: list[str] = []
            seen_alone: list[bool] = []
            orig_into = unit_mod.LivingChange._into_sqlite
            orig_emit = unit_mod.LivingChange._emit_v6

            def wrapped_into(self_obj, state, rows, beside, alone):  # type: ignore[no-untyped-def]
                seen_alone.append(bool(alone))
                return orig_into(self_obj, state, rows, beside, alone)

            def wrapped_emit(self_obj, state, rows, beside, before_keys, changed_tables):  # type: ignore[no-untyped-def]
                conn_ref = self_obj._db.connection()
                conn_ref.set_trace_callback(lambda sql: traced.append(sql) if "SELECT" in sql else None)
                try:
                    return orig_emit(self_obj, state, rows, beside, before_keys, changed_tables)
                finally:
                    try:
                        conn_ref.set_trace_callback(None)
                    except sqlite3.ProgrammingError:
                        pass

            with mock.patch.object(unit_mod.LivingChange, "_into_sqlite", wrapped_into), mock.patch.object(unit_mod.LivingChange, "_emit_v6", wrapped_emit):
                with codec.change(str(dumps)) as unit:
                    row = unit.get("node", ("n1",))
                    assert row is not None
                    unit.put("node", [{**row, "summary": "updated summary"}])
                    self.assertEqual(unit.keep(), ())

            self.assertEqual(seen_alone, [True])
            self.assertEqual([q for q in traced if "chunk_locator" in q or 'FROM "chunk"' in q], [], traced)
            after_inc = {p.name: p.read_bytes() for p in sorted(dumps.glob("*.sql"))}
            loaded = read_rows(codec, str(dumps))
            self.assertEqual(loaded.get("node", ("n1",))["summary"], "updated summary")
            self.assertEqual(loaded.get("node", ("n2",))["summary"], "second")
            self.assertEqual(len(loaded.table("chunk")), 1)

            # Byte-for-byte identical to a full encode_from_state rewrite of the same rows and uids.
            with codec.look(str(dumps)) as seen:
                st = seen.state()
                full_emitted = sqldump6.encode_from_state(st.rows, st.uids, times=seen.times().get("node:n1", ()), notes=[], deleted_lines=None)
            for name in ("source", "node", "node_module", "edge", "chunk", "chunk_locator", "chunk_anchor"):
                self.assertEqual(after_inc[f"{name}.sql"], full_emitted[name], name)

    def test_chunk_only_alone_write_preserves_chunk_node(self) -> None:
        """B1: chunk-only incremental alone write must not wipe chunk_node.sql."""
        from tests.living_codec import LivingCodec

        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp).resolve()
            kb = top / "kb"
            dumps = kb / "dumps"
            dumps.mkdir(parents=True)
            (kb / "kb.toml").write_text('pack = "packs/code-repo"\nstore = "sqlite"\ncodec = "sqldump-6"\n', encoding="utf-8")
            pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
            codec = LivingCodec(top / "cache", pack=pack, dump_format="sqldump-6")
            with codec.change(str(dumps)) as unit:
                unit.put("source", [{"name": "s1", "kind": "code", "location": "src", "main_branch": "main", "settings_json": "{}"}])
                unit.put("node", [{"id": "n1", "type": "module", "label": "N1", "summary": "s", "attrs_json": '{"path":"a.py"}', "origin": "owner", "confidence": "heuristic"}])
                unit.put("chunk", [{"chunk_id": "c1", "source": "s1", "locator_json": '{"path":"a.py","line":1}', "parent_id": None, "anchor_json": '{"sha256":"abc"}', "text": "hello"}])
                unit.put("chunk_node", [{"chunk_id": "c1", "node_id": "n1", "origin": "agent", "confidence": "heuristic"}])
                self.assertEqual(unit.keep(), ())
            before_cn = (dumps / "chunk_node.sql").read_bytes()
            self.assertTrue(before_cn)

            with codec.change(str(dumps)) as unit:
                c = unit.get("chunk", ("c1",))
                assert c is not None
                unit.put("chunk", [{**c, "locator_json": '{"path":"a.py","line":2}'}])
                self.assertEqual(unit.keep(), ())
            self.assertEqual((dumps / "chunk_node.sql").read_bytes(), before_cn)

    def test_split_v6_wiki_passes_whole_check_and_merge_plan(self) -> None:
        """B2: split 8 MiB table parts pass _whole (says_same), faults_of_files, and plan_commit_takes."""
        import os
        import subprocess
        from unittest import mock

        from gungye_wiki.adapters.clock import SystemClock
        from gungye_wiki.adapters.git_merge import plan_commit_takes
        from gungye_wiki.adapters.store.first import RowsFirst
        from gungye_wiki.adapters.store.made_anew import faults_of_files
        from gungye_wiki.domain import table_parts
        from scripts._wiring import make_codec
        from tests.living_codec import LivingCodec

        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp).resolve()
            kb = top / "kb"
            dumps = kb / "dumps"
            dumps.mkdir(parents=True)
            (kb / "kb.toml").write_text('pack = "packs/code-repo"\nstore = "sqlite"\ncodec = "sqldump-6"\n', encoding="utf-8")
            pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
            with mock.patch.object(table_parts, "LIMIT", 400):
                codec = LivingCodec(top / "cache", pack=pack, dump_format="sqldump-6")
                with codec.change(str(dumps)) as unit:
                    unit.put("source", [{"name": "s1", "kind": "code", "location": "src", "main_branch": "main", "settings_json": "{}"}])
                    unit.put("node", [
                        {"id": f"mod.{i:02d}", "type": "module", "label": f"M{i}", "summary": "s", "attrs_json": f'{{"path":"m{i:02d}.py"}}', "origin": "owner", "confidence": "heuristic"}
                        for i in range(20)
                    ])
                    self.assertEqual(unit.keep(), ())
                self.assertTrue((dumps / "node").is_dir())
                env = {**os.environ, "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@e.com", "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@e.com"}
                subprocess.run(["git", "-C", str(kb), "init", "-q", "-b", "main"], check=True, env=env)
                subprocess.run(["git", "-C", str(kb), "add", "."], check=True, env=env)
                subprocess.run(["git", "-C", str(kb), "commit", "-qm", "init"], check=True, env=env)

                fresh = LivingCodec(top / "cache2", pack=pack, dump_format="sqldump-6")
                with fresh.look(str(dumps)) as seen:
                    self.assertTrue(seen.as_written())
                mem_factory = lambda: make_codec("sqldump-6", None, SystemClock(), RowsFirst(lambda: None, pack))  # noqa: E731
                self.assertEqual(faults_of_files(mem_factory(), dumps, "sqldump-6"), [])
                files, open_torn, _, errs = plan_commit_takes(kb, "sqldump-6", mem_factory, {})
                self.assertEqual((open_torn, errs), ([], []))
                self.assertTrue(any(n.startswith("node/") for n in files))

    def test_short_way_rejects_empty_detail_evidence_tampering(self) -> None:
        """B3: ShortWay must fall back to _whole on add/delete/PK-swap of empty-detail evidence rows."""
        import os

        from gungye_wiki.domain.model import DumpFormatError
        from tests.living_codec import LivingCodec

        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp).resolve()
            pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
            for mode in ("add", "delete", "swap"):
                with self.subTest(mode=mode):
                    kb = top / f"kb-{mode}"
                    dumps = kb / "dumps"
                    dumps.mkdir(parents=True)
                    (kb / "kb.toml").write_text('pack = "packs/code-repo"\nstore = "sqlite"\ncodec = "sqldump-6"\n', encoding="utf-8")
                    codec = LivingCodec(top / f"cache-{mode}", pack=pack, dump_format="sqldump-6")
                    with codec.change(str(dumps)) as unit:
                        unit.put("source", [{"name": "s1", "kind": "code", "location": "src", "main_branch": "main", "settings_json": "{}"}])
                        unit.put("node", [
                            {"id": "n1", "type": "module", "label": "N1", "summary": "s", "attrs_json": '{"path":"a.py"}', "origin": "owner", "confidence": "heuristic"},
                            {"id": "n2", "type": "module", "label": "N2", "summary": "s", "attrs_json": '{"path":"b.py"}', "origin": "owner", "confidence": "heuristic"},
                        ])
                        unit.put("evidence", [
                            {"row_key": "node:n1", "seq": 1, "kind": "doc", "source": "s1", "locator_json": "{}", "anchor_json": "{}"},
                            {"row_key": "node:n2", "seq": 1, "kind": "doc", "source": "s1", "locator_json": "{}", "anchor_json": "{}"},
                        ])
                        self.assertEqual(unit.keep(), ())
                    ev_path = dumps / "evidence.sql"
                    lines = ev_path.read_text(encoding="utf-8").splitlines()
                    if mode == "add":
                        extra = sqldump6.format_insert("evidence", sqldump6.core_columns("evidence"), {
                            "row_key": "node:n2", "seq": 2, "kind": "doc", "source": "s1",
                            sqldump6.DETAIL_SHA: None, "uid": "9999999999999",
                        })
                        lines.append(extra)
                    elif mode == "delete":
                        lines = lines[:1]
                    else:
                        lines = [lines[1].replace("'node:n2'", "'node:n1'"), lines[0].replace("'node:n1'", "'node:n2'")]
                    ev_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
                    os.utime(ev_path, ns=(ev_path.stat().st_atime_ns, ev_path.stat().st_mtime_ns - 10**10))
                    if mode == "swap":
                        with codec.look(str(dumps)) as seen:
                            self.assertFalse(seen.as_written())
                            ferrs = seen.format_errors()
                            self.assertTrue(
                                any("evidence_locator.sql" in e or "evidence_anchor.sql" in e for e in ferrs),
                                ferrs,
                            )
                    else:
                        with self.assertRaises(DumpFormatError):
                            with codec.look(str(dumps)) as seen:
                                seen.everything()

    def test_source_index_none_child_attr_and_child_validation(self) -> None:
        """B5, M2, M3: None source_index attrs round-trip; orphan/bad child attrs fail cleanly."""
        from gungye_wiki.domain.sqldump6_child_attrs import decode_signature, decode_table_indexes

        rows = {
            "source": [{"name": "s1", "kind": "code", "location": "src", "main_branch": "main", "settings_json": "{}"}],
            "node": [{
                "id": "idx.s1", "type": "source_index", "label": "idx", "summary": "",
                "attrs_json": json.dumps({"methods": None, "coverage": "a=1"}),
                "origin": "owner", "confidence": "heuristic",
            }],
        }
        encoded = sqldump6.encode_tables(rows, {"source": [1], "node": [2]}, times=[], notes=[], deleted_lines=None)
        parsed, errs = sqldump6.parse_files(encoded, strict=True)
        self.assertEqual(errs, [])
        self.assertIn("methods", json.loads(parsed["node"][0]["attrs_json"]))
        self.assertIsNone(json.loads(parsed["node"][0]["attrs_json"])["methods"])

        with self.assertRaisesRegex(ValueError, "orphan key_seq=99"):
            decode_table_indexes([], [(99, 0, "id")])
        with self.assertRaisesRegex(ValueError, "unexpected signature n=1"):
            decode_signature([(0, None)], [(1, 0, "x", None, 0, 0, 0)])

        bad_files = dict(encoded)
        bad_files["node_source_index_entry"] = (
            sqldump6.format_insert("node_source_index_entry", ("node_uid", "list", "seq", "name", "value"), {
                "node_uid": "0000000000002", "list": "unaccounted", "seq": 0, "name": "k", "value": "notanint",
            }) + "\n"
        ).encode("utf-8")
        _, soft_errs = sqldump6.parse_files(bad_files, strict=False)
        self.assertTrue(any("notanint" in e or "node_source_index_entry" in e for e in soft_errs), soft_errs)


if __name__ == "__main__":
    unittest.main()
