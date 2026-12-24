"""Reads of the stored rows as they are, and of the state of the file."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Sequence
from typing import Any

from kagkit.adapters.store.opened import Opened
from kagkit.domain.model import TABLE_ORDER, TABLE_SPECS, Rows, StoreUnreadableError
from kagkit.domain.record_date import RowTimes


class Stored(Opened):
    def evidence(self, row_key: str) -> list[dict[str, Any]]:
        if not self.db_path.is_file():
            return []
        cols = ", ".join(f'"{c}"' for c in TABLE_SPECS["evidence"][0])
        with self._read() as conn:
            cur = conn.execute(f"SELECT {cols} FROM evidence WHERE row_key = ? ORDER BY seq", (row_key,))
            return [dict(r) for r in cur.fetchall()]

    def evidence_of(self, row_keys: Collection[str]) -> dict[str, list[dict[str, Any]]]:
        found: dict[str, list[dict[str, Any]]] = {key: [] for key in row_keys}
        if not found or not self.db_path.is_file():
            return found
        cols = ", ".join(f'"{c}"' for c in TABLE_SPECS["evidence"][0])
        with self._read() as conn:
            for row in conn.execute(
                f"SELECT {cols} FROM evidence WHERE row_key IN (SELECT value FROM json_each(?)) ORDER BY row_key, seq", (json.dumps(list(found)),)):
                found[row["row_key"]].append(dict(row))
        return found

    def load_all(self, without: tuple[str, ...] = ()) -> Rows:
        if not self.db_path.is_file():
            return Rows.empty()
        with self._read() as conn:
            tables: dict[str, list[dict[str, Any]]] = {}
            for table in (t for t in TABLE_ORDER if t not in without):
                cols, _ = TABLE_SPECS[table]
                col_sql = ", ".join(f'"{c}"' for c in cols)
                cur = conn.execute(f'SELECT {col_sql} FROM "{table}"')
                tables[table] = [dict(r) for r in cur.fetchall()]
            return Rows(tables)

    def chunks(self, ids: Collection[str]) -> list[dict[str, Any]]:
        with self._read() as conn:
            return [dict(r, score=0.0, by_title=False) for r in conn.execute(
                "SELECT chunk_id, source, locator_json, anchor_json, parent_id, text FROM chunk WHERE chunk_id IN (SELECT value FROM json_each(?)) ORDER BY chunk_id",
                (json.dumps(sorted(ids)),))]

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
        with self._read() as conn:
            visited: set[str] = set(ids)
            ring = list(dict.fromkeys(ids))  # the rows of one step; all their relations are read together
            edges_seen: dict[tuple[str, str, str], dict[str, Any]] = {}

            ends = [end for end, ways in (("src", ("out", "both")), ("dst", ("in", "both"))) if direction in ways]
            for _ in range(max_depth):
                further: dict[str, None] = {}
                for end in ends if ring else ():
                    sql = f"SELECT src, rel, dst, origin, confidence FROM edge WHERE {end} IN (SELECT value FROM json_each(?))"
                    for er in conn.execute(sql + (" AND rel = ?" if rel else ""), (json.dumps(ring), *([rel] if rel else ()))):
                        edges_seen[er["src"], er["rel"], er["dst"]] = dict(er)
                        further |= dict.fromkeys(nxt for nxt in (er["src"], er["dst"]) if nxt not in visited)
                visited |= further.keys()
                ring = list(further)

            if not visited:
                return [], []
            node_rows = conn.execute(
                "SELECT id, type, label, summary, attrs_json, origin, confidence "
                "FROM node WHERE id IN (SELECT value FROM json_each(?)) ORDER BY id",
                (json.dumps(sorted(visited)),),
            ).fetchall()
            nodes = [dict(r) for r in node_rows]
            edges = [edges_seen[k] for k in sorted(edges_seen)]
            return nodes, edges

    def _rows(self, table: str, rest: str, given: Sequence[Any] = ()) -> list[dict[str, Any]]:
        if not self.db_path.is_file():
            return []
        cols = ", ".join(f'"{c}"' for c in TABLE_SPECS[table][0])
        with self._read() as conn:
            return [dict(r) for r in conn.execute(f"SELECT {cols} FROM {table} {rest}", given)]

    def by_id(self, table: str, ids: Collection[str]) -> list[dict[str, Any]]:
        key = {"node": "id", "chunk": "chunk_id"}[table]
        return self._rows(table, f"WHERE {key} IN (SELECT value FROM json_each(?)) ORDER BY {key}", (json.dumps(sorted(ids)),)) if ids else []

    def passages_in(self, documents: Collection[tuple[str, str]]) -> list[dict[str, Any]]:
        of_source: dict[str, list[str]] = {}
        for source, document in sorted(documents):
            of_source.setdefault(source, []).append(document)
        return [row for source, names in of_source.items() for row in self._rows(
            "chunk", "WHERE source = ? AND json_extract(locator_json, '$.doc_id') IN (SELECT value FROM json_each(?)) ORDER BY chunk_id",
            (source, json.dumps(names)))]

    def sources_read(self) -> list[dict[str, Any]]:
        if not self.db_path.is_file():
            return []
        with self._read() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT s.name AS source FROM source s WHERE EXISTS (SELECT 1 FROM chunk c WHERE c.source = s.name) ORDER BY s.name")]

    def links_of(self, end: str, ids: Collection[str]) -> list[tuple[str, str, bool]]:
        if end not in ("chunk_id", "node_id"):
            raise ValueError(f"no end of a link: {end!r}")
        if not ids or not self.db_path.is_file():
            return []
        with self._read() as conn:
            return [(r["chunk_id"], r["node_id"], table == "chunk_node") for table in ("chunk_node", "chunk_node_rule") for r in conn.execute(
                f"SELECT chunk_id, node_id FROM {table} WHERE {end} IN (SELECT value FROM json_each(?)) ORDER BY chunk_id, node_id", (json.dumps(sorted(ids)),))]

    def terms_of(self, concept: str) -> list[dict[str, Any]]:
        cols = ", ".join(f'"{c}"' for c in TABLE_SPECS["term"][0])
        with self._read() as conn:
            return [dict(r) for r in conn.execute(f"SELECT {cols} FROM term WHERE concept = ? ORDER BY term", (concept,))]

    def term_rules(self, words: Collection[str] | None = None) -> list[dict[str, str]]:
        """All of them, or those of these words."""
        if not self.db_path.is_file():
            return []
        try:
            with self._read() as conn:
                return [
                    dict(r)
                    for r in conn.execute(
                        "SELECT term, node_id, rule_kind FROM term_rule"
                        + (" WHERE term IN (SELECT value FROM json_each(?))" if words is not None else "") + " ORDER BY term, node_id, rule_kind",
                        (json.dumps(sorted(words)),) if words is not None else ())
                ]
        except sqlite3.DatabaseError as exc:
            raise StoreUnreadableError(f"{self.db_path.name} cannot be read as a database of this program ({exc})") from exc

    def chunk_node_rules(self) -> list[dict[str, str]]:
        if not self.db_path.is_file():
            return []
        with self._read() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT chunk_id, node_id, matched_literal FROM chunk_node_rule ORDER BY chunk_id, node_id"
                ).fetchall()
            ]

    def row_times(self, keys: Collection[str]) -> RowTimes:
        """The times of these rows: None for one without times, and no entry for one that is not in the store."""
        with self._read() as conn:
            since = conn.execute("SELECT value FROM build_info WHERE key = 'times_since'").fetchone()
            return RowTimes(json.loads(since[0]) if since else None, {r[0]: None if r[3] is None else [r[1], r[2], bool(r[3])] for r in conn.execute(
                "SELECT i.row_key, t.created_at, t.updated_at, t.elsewhere FROM item i LEFT JOIN row_time t ON t.uid = i.uid"
                " WHERE i.row_key IN (SELECT value FROM json_each(?))", (json.dumps(sorted(keys)),))})

    def fingerprint(self) -> str | None:
        if not self.db_path.is_file():
            return None
        try:
            with self._read() as conn:
                row = conn.execute("SELECT value FROM build_info WHERE key = 'fingerprint'").fetchone()
                return str(row["value"]) if row else None
        except sqlite3.Error:
            return None

    def integrity_check(self) -> list[str]:
        if not self.db_path.is_file():
            return ["store db missing"]
        with self._read() as conn:
            fk = conn.execute("PRAGMA foreign_key_check").fetchall()
            return [f"fk violation in {r[0]} rowid={r[1]} target={r[2]}" for r in fk]
