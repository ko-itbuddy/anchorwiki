"""SQLite derived KnowledgeStore adapter (STRICT, WITHOUT ROWID, FTS5)."""

from __future__ import annotations

import json
import sqlite3
from collections import deque
from pathlib import Path
from typing import Any

from kagkit.domain.derived import (
    build_fts_match_expr,
    derive_chunk_node_rules,
    derive_term_rules,
    node_id_tokens,
)
from kagkit.domain.model import (
    CONFIDENCE_VALUES,
    ORIGIN_VALUES,
    TABLE_ORDER,
    TABLE_SPECS,
    VERDICT_VALUES,
    ApplyResult,
    Change,
    Rows,
)
from kagkit.domain.pack_schema import Pack
from kagkit.domain.validator import generate_sqlite_ddl


class SqliteStore:
    name = "sqlite"

    def __init__(self, db_path: str) -> None:
        self.db_path = Path(db_path)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _populate_vocab(self, conn: sqlite3.Connection, pack: Pack) -> None:
        for tkey, tspec in sorted(pack.node_types.items()):
            fields_map = {
                fn: {"type": fs.field_type, "required": fs.required}
                for fn, fs in sorted(tspec.fields.items())
            }
            conn.execute(
                "INSERT INTO vocab_node_type (key, label_ko, fields_json) VALUES (?, ?, ?)",
                (tkey, tspec.label_ko, json.dumps(fields_map, ensure_ascii=False, sort_keys=True)),
            )
        for rkey, rspec in sorted(pack.rels.items()):
            conn.execute(
                "INSERT INTO vocab_rel (key, label_ko, src_types_json, dst_types_json) VALUES (?, ?, ?, ?)",
                (
                    rkey,
                    rspec.label_ko,
                    json.dumps(list(rspec.src), ensure_ascii=False),
                    json.dumps(list(rspec.dst), ensure_ascii=False),
                ),
            )
        for ck in sorted(pack.all_concept_rels()):
            conn.execute("INSERT INTO vocab_concept_rel (key) VALUES (?)", (ck,))
        for ek, es in sorted(pack.evidence_kinds.items()):
            conn.execute(
                "INSERT INTO vocab_evidence_kind (key, adapter, locator_schema_json) VALUES (?, ?, ?)",
                (ek, es.adapter, json.dumps(es.locator_schema, ensure_ascii=False, sort_keys=True)),
            )
        for v in CONFIDENCE_VALUES:
            conn.execute("INSERT INTO vocab_confidence (key) VALUES (?)", (v,))
        for v in ORIGIN_VALUES:
            conn.execute("INSERT INTO vocab_origin (key) VALUES (?)", (v,))
        for v in VERDICT_VALUES:
            conn.execute("INSERT INTO vocab_verdict (key) VALUES (?)", (v,))

    def _insert_row(self, conn: sqlite3.Connection, table: str, row: dict[str, Any]) -> None:
        cols, _ = TABLE_SPECS[table]
        placeholders = ", ".join("?" for _ in cols)
        col_sql = ", ".join(f'"{c}"' for c in cols)
        conn.execute(
            f'INSERT INTO "{table}" ({col_sql}) VALUES ({placeholders})',
            tuple(row[c] for c in cols),
        )

    def _upsert_row(self, conn: sqlite3.Connection, table: str, row: dict[str, Any]) -> None:
        cols, pk_cols = TABLE_SPECS[table]
        placeholders = ", ".join("?" for _ in cols)
        col_sql = ", ".join(f'"{c}"' for c in cols)
        pk_sql = ", ".join(f'"{c}"' for c in pk_cols)
        non_pk = [c for c in cols if c not in pk_cols]
        if non_pk:
            update_sql = ", ".join(f'"{c}" = excluded."{c}"' for c in non_pk)
            sql = (
                f'INSERT INTO "{table}" ({col_sql}) VALUES ({placeholders}) '
                f"ON CONFLICT ({pk_sql}) DO UPDATE SET {update_sql}"
            )
        else:
            sql = f'INSERT INTO "{table}" ({col_sql}) VALUES ({placeholders}) ON CONFLICT ({pk_sql}) DO NOTHING'
        conn.execute(sql, tuple(row[c] for c in cols))

    def rebuild(self, rows: Rows, pack: Pack, fingerprint: str) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.db_path.with_suffix(self.db_path.suffix + ".tmp")
        if tmp_path.exists():
            tmp_path.unlink()
        conn = sqlite3.connect(str(tmp_path))
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA defer_foreign_keys = ON")
            for stmt in generate_sqlite_ddl(pack):
                conn.execute(stmt)
            self._populate_vocab(conn, pack)

            for table in TABLE_ORDER:
                for row in rows.table(table):
                    self._insert_row(conn, table, row)

            # Derived tables
            for node in rows.table("node"):
                conn.execute(
                    "INSERT INTO node_fts (id, id_tokens, label, summary) VALUES (?, ?, ?, ?)",
                    (node["id"], node_id_tokens(node["id"]), node["label"], node["summary"]),
                )
            for chunk in rows.table("chunk"):
                conn.execute(
                    "INSERT INTO chunk_fts (chunk_id, text) VALUES (?, ?)",
                    (chunk["chunk_id"], chunk["text"]),
                )
            for tr in derive_term_rules(rows, pack):
                conn.execute(
                    "INSERT INTO term_rule (term, node_id, rule_kind) VALUES (?, ?, ?)",
                    (tr["term"], tr["node_id"], tr["rule_kind"]),
                )
            for cnr in derive_chunk_node_rules(rows):
                conn.execute(
                    "INSERT INTO chunk_node_rule (chunk_id, node_id, matched_literal) VALUES (?, ?, ?)",
                    (cnr["chunk_id"], cnr["node_id"], cnr["matched_literal"]),
                )

            conn.execute(
                "INSERT INTO build_info (key, value) VALUES ('fingerprint', ?)",
                (fingerprint,),
            )
            conn.execute(
                "INSERT INTO build_info (key, value) VALUES ('pack', ?)",
                (f"{pack.name}@{pack.version}",),
            )
            conn.commit()
        except Exception:
            conn.close()
            if tmp_path.exists():
                tmp_path.unlink()
            raise
        conn.close()
        tmp_path.replace(self.db_path)

    def load_all(self) -> Rows:
        if not self.db_path.is_file():
            return Rows.empty()
        conn = self._connect()
        try:
            tables: dict[str, list[dict[str, Any]]] = {}
            for table in TABLE_ORDER:
                cols, _ = TABLE_SPECS[table]
                col_sql = ", ".join(f'"{c}"' for c in cols)
                cur = conn.execute(f'SELECT {col_sql} FROM "{table}"')
                tables[table] = [dict(r) for r in cur.fetchall()]
            return Rows(tables)
        finally:
            conn.close()

    def apply(self, changes: list[Change], pack: Pack) -> ApplyResult:
        if not self.db_path.is_file():
            return ApplyResult(ok=False, error="store db does not exist; run build first")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            applied = 0
            for ch in changes:
                if ch.table not in TABLE_SPECS:
                    raise ValueError(f"unknown table {ch.table!r}")
                if ch.op == "upsert":
                    if ch.table == "review":
                        # Review is strictly append-only; use INSERT so triggers/PK reject overwrite.
                        self._insert_row(conn, ch.table, ch.row)
                    else:
                        self._upsert_row(conn, ch.table, ch.row)
                    applied += 1
                elif ch.op == "delete":
                    _, pk_cols = TABLE_SPECS[ch.table]
                    where = " AND ".join(f'"{c}" = ?' for c in pk_cols)
                    conn.execute(
                        f'DELETE FROM "{ch.table}" WHERE {where}',
                        tuple(ch.row[c] for c in pk_cols),
                    )
                    applied += 1
                else:
                    raise ValueError(f"unknown change op {ch.op!r}")
            fk_issues = conn.execute("PRAGMA foreign_key_check").fetchall()
            if fk_issues:
                raise sqlite3.IntegrityError(f"foreign_key_check failed: {len(fk_issues)} violation(s)")
            # Refresh derived FTS/rule tables for changed rows inside same tx.
            if any(c.table == "node" for c in changes):
                conn.execute("DELETE FROM node_fts")
                for n in conn.execute("SELECT id, label, summary FROM node").fetchall():
                    conn.execute(
                        "INSERT INTO node_fts (id, id_tokens, label, summary) VALUES (?, ?, ?, ?)",
                        (n["id"], node_id_tokens(n["id"]), n["label"], n["summary"]),
                    )
            if any(c.table == "chunk" for c in changes):
                conn.execute("DELETE FROM chunk_fts")
                for c in conn.execute("SELECT chunk_id, text FROM chunk").fetchall():
                    conn.execute(
                        "INSERT INTO chunk_fts (chunk_id, text) VALUES (?, ?)",
                        (c["chunk_id"], c["text"]),
                    )
            conn.commit()
            return ApplyResult(ok=True, applied=applied)
        except (sqlite3.Error, ValueError) as exc:
            conn.rollback()
            return ApplyResult(ok=False, error=str(exc))
        finally:
            conn.close()

    def search_nodes(
        self, query_terms: list[str], types: list[str] | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        if not self.db_path.is_file():
            return []
        expr = build_fts_match_expr(query_terms)
        if not expr:
            return []
        conn = self._connect()
        try:
            sql = (
                "SELECT n.id, n.type, n.label, n.summary, n.attrs_json, n.origin, n.confidence, "
                "bm25(node_fts) AS rank "
                "FROM node_fts "
                "JOIN node n ON n.id = node_fts.id "
                "WHERE node_fts MATCH ? "
            )
            params: list[Any] = [expr]
            if types:
                placeholders = ", ".join("?" for _ in types)
                sql += f"AND n.type IN ({placeholders}) "
                params.extend(types)
            sql += "ORDER BY rank ASC, n.id ASC LIMIT ?"
            params.append(limit)
            rows = conn.execute(sql, params).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["score"] = round(-float(d.pop("rank")), 6)
                out.append(d)
            return out
        finally:
            conn.close()

    def search_chunks(self, query_terms: list[str], limit: int = 20) -> list[dict[str, Any]]:
        if not self.db_path.is_file():
            return []
        expr = build_fts_match_expr(query_terms)
        if not expr:
            return []
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT c.chunk_id, c.source, c.locator_json, c.anchor_json, c.parent_id, c.text, "
                "bm25(chunk_fts) AS rank "
                "FROM chunk_fts "
                "JOIN chunk c ON c.chunk_id = chunk_fts.chunk_id "
                "WHERE chunk_fts MATCH ? "
                "ORDER BY rank ASC, c.chunk_id ASC LIMIT ?",
                (expr, limit),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["score"] = round(-float(d.pop("rank")), 6)
                out.append(d)
            return out
        finally:
            conn.close()

    def neighbours(
        self,
        ids: list[str],
        rel: str | None = None,
        direction: str = "both",
        depth: int = 1,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        if not self.db_path.is_file() or not ids:
            return [], []
        max_depth = min(max(depth, 0), 2)
        conn = self._connect()
        try:
            visited: set[str] = set(ids)
            queue: deque[tuple[str, int]] = deque((nid, 0) for nid in ids)
            edges_seen: dict[tuple[str, str, str], dict[str, Any]] = {}

            while queue:
                cur, d = queue.popleft()
                if d >= max_depth:
                    continue
                clauses: list[str] = []
                params: list[Any] = []
                if direction in ("out", "both"):
                    clauses.append("src = ?")
                    params.append(cur)
                if direction in ("in", "both"):
                    clauses.append("dst = ?")
                    params.append(cur)
                if not clauses:
                    continue
                sql = f"SELECT src, rel, dst, origin, confidence FROM edge WHERE ({' OR '.join(clauses)})"
                if rel:
                    sql += " AND rel = ?"
                    params.append(rel)
                sql += " ORDER BY src, rel, dst"
                for er in conn.execute(sql, params).fetchall():
                    edge = dict(er)
                    key = (edge["src"], edge["rel"], edge["dst"])
                    edges_seen[key] = edge
                    for nxt in (edge["src"], edge["dst"]):
                        if nxt not in visited:
                            visited.add(nxt)
                            queue.append((nxt, d + 1))

            if not visited:
                return [], []
            placeholders = ", ".join("?" for _ in visited)
            node_rows = conn.execute(
                f"SELECT id, type, label, summary, attrs_json, origin, confidence "
                f"FROM node WHERE id IN ({placeholders}) ORDER BY id",
                sorted(visited),
            ).fetchall()
            nodes = [dict(r) for r in node_rows]
            edges = [edges_seen[k] for k in sorted(edges_seen)]
            return nodes, edges
        finally:
            conn.close()

    def term_rules(self) -> list[dict[str, str]]:
        if not self.db_path.is_file():
            return []
        conn = self._connect()
        try:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT term, node_id, rule_kind FROM term_rule ORDER BY term, node_id, rule_kind"
                ).fetchall()
            ]
        finally:
            conn.close()

    def chunk_node_rules(self) -> list[dict[str, str]]:
        if not self.db_path.is_file():
            return []
        conn = self._connect()
        try:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT chunk_id, node_id, matched_literal FROM chunk_node_rule ORDER BY chunk_id, node_id"
                ).fetchall()
            ]
        finally:
            conn.close()

    def fingerprint(self) -> str | None:
        if not self.db_path.is_file():
            return None
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT value FROM build_info WHERE key = 'fingerprint'"
            ).fetchone()
            return str(row["value"]) if row else None
        except sqlite3.Error:
            return None
        finally:
            conn.close()

    def integrity_check(self) -> list[str]:
        if not self.db_path.is_file():
            return ["store db missing"]
        conn = self._connect()
        try:
            fk = conn.execute("PRAGMA foreign_key_check").fetchall()
            return [f"fk violation in {r[0]} rowid={r[1]} target={r[2]}" for r in fk]
        finally:
            conn.close()
