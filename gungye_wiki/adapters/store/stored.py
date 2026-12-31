"""Reads of the stored rows as they are, and of the state of the file."""

from __future__ import annotations

import functools
import json
import sqlite3
from collections.abc import Collection
from typing import Any

import peewee as pw

from gungye_wiki.adapters.store.opened import CHUNK_SIZE, Opened, _ordered, ask_in_cached, chunk_limit, dicts_in_cached, pad_in_bucket
from gungye_wiki.adapters.store.read_models import CHUNK, CHUNK_LOCATOR, ITEM, ROW_TIME, TERM_RULE, VIEW, cols, stored_columns
from gungye_wiki.domain.model import TABLE_ORDER, Rows, StoreUnreadableError
from gungye_wiki.domain.passages import document_of
from gungye_wiki.domain.personal_data import document_of as personal_document
from gungye_wiki.domain.record_date import RowTimes
from gungye_wiki.domain.relation_values import COLUMN as VALUES


def _normalize_rels(rel: str | Collection[str] | None) -> tuple[str, ...] | None:
    """None = all relations; () = no relations match; non-empty tuple = sorted unique relation keys."""
    if rel is None:
        return None
    if isinstance(rel, str):
        return (rel,)
    return tuple(sorted(set(rel)))


def _walk_edge_uids(
    conn: sqlite3.Connection,
    seed_ids: Collection[str],
    rels: tuple[str, ...] | None,
    direction: str,
    max_depth: int,
) -> tuple[set[int], set[int], dict[int, str]]:
    """Phase 1: walks integer `edge_row` covering indexes with bucketed IN; zero VIEW joins or hydration."""
    seed_rows = ask_in_cached(conn, "node", ("uid", "id"), "id", sorted(set(seed_ids)))
    uid_to_id: dict[int, str] = {int(u): str(i) for u, i in seed_rows}
    visited: set[int] = set(uid_to_id)
    if max_depth <= 0 or (rels is not None and not rels):
        return visited, set(), uid_to_id
    ring = sorted(visited)
    edge_uids: set[int] = set()
    ends = [col for col, ways in (("src", ("out", "both")), ("dst", ("in", "both"))) if direction in ways]
    extra = ("rel", rels) if rels else None
    for _ in range(max_depth):
        if not ring or not ends:
            break
        further: set[int] = set()
        for end_col in ends:
            for euid, src_u, dst_u in ask_in_cached(conn, "edge_row", ("uid", "src", "dst"), end_col, ring, extra_in=extra):
                edge_uids.add(int(euid))
                nxt = int(dst_u) if end_col == "src" else int(src_u)
                if nxt not in visited:
                    further.add(nxt)
        visited |= further
        ring = sorted(further)
    return visited, edge_uids, uid_to_id


@functools.lru_cache(maxsize=64)
def _passages_beside_sql(bucket_size: int) -> str:
    marks = ", ".join("?" * bucket_size)
    return (
        f"SELECT c.uid, c.chunk_id FROM chunk_locator cl JOIN chunk_row c ON c.uid = cl.chunk_uid "
        f"WHERE cl.doc_id IN ({marks}) AND c.source = ?"
    )


def passages_beside(conn: sqlite3.Connection, documents: Collection[tuple[str, str]]) -> list[dict[str, Any]]:
    """The id, source and place of every passage of these documents (source, document) via indexed `chunk_locator`."""
    from gungye_wiki.adapters.store.subtypes import hydrate

    found: list[dict[str, Any]] = []
    limit = chunk_limit(conn, CHUNK_SIZE)
    for source in sorted({source for source, _ in documents}):
        src_row = conn.execute("SELECT uid FROM source WHERE name = ?", (source,)).fetchone()
        if src_row is None:
            continue
        src_uid = int(src_row[0])
        names = sorted({document for of, document in documents if of == source})
        raw_rows: list[tuple[Any, ...]] = []
        for chunk in pw.chunked(names, limit):
            padded = pad_in_bucket(list(chunk), limit)
            raw_rows.extend(conn.execute(_passages_beside_sql(len(padded)), [*padded, src_uid]).fetchall())
        raw_rows.extend(
            conn.execute(
                "SELECT c.uid, c.chunk_id FROM chunk_locator cl JOIN chunk_row c ON c.uid = cl.chunk_uid "
                "WHERE cl.doc_id IS NULL AND c.source = ?",
                (src_uid,),
            ).fetchall()
        )
        uid_rows = [(int(uid), {"chunk_id": cid, "source": source}) for uid, cid in raw_rows]
        hydrate(conn, "chunk", uid_rows)
        name_set = set(names)
        found += [row for _, row in uid_rows if document_of(row["locator_json"]) in name_set]
    return found


def _in_documents(row: dict[str, Any], names: set[str]) -> bool:
    wanted = names - {"", "snapshots/"}
    if not wanted:
        return False
    locator, anchor = json.loads(row["locator_json"]), json.loads(row["anchor_json"])
    snap = str(anchor.get("snapshot") or "")
    return (personal_document(locator) in wanted or document_of(row["locator_json"]) in wanted
            or str(anchor.get("file") or "") in wanted or (bool(snap) and f"snapshots/{snap}" in wanted))


class Stored(Opened):
    def evidence(self, row_key: str) -> list[dict[str, Any]]:
        return self.evidence_of([row_key])[row_key]

    def evidence_of(self, row_keys: Collection[str]) -> dict[str, list[dict[str, Any]]]:
        found: dict[str, list[dict[str, Any]]] = {key: [] for key in row_keys}
        if not found or not self.db_path.is_file():
            return found
        sorted_keys = sorted(found)
        bucket = self._cache_bucket("evidence", "row_key")
        missing: list[str] = []
        if bucket is not None:
            for key in sorted_keys:
                cached = bucket.get(key)
                if cached is not None:
                    found[key] = [dict(r) for r in cached]
                else:
                    missing.append(key)
        else:
            missing = sorted_keys
        if missing:
            from gungye_wiki.adapters.store.subtypes import hydrate

            names = stored_columns("evidence")
            with self._read() as conn:
                raw_rows = ask_in_cached(conn, "evidence", ("uid", *names), "row_key", missing)
                uid_rows = [(int(u), dict(zip(names, vals))) for u, *vals in raw_rows]
                if uid_rows:
                    hydrate(conn, "evidence", uid_rows)
                    rows = [_ordered("evidence", r) for _, r in uid_rows]
                    rows.sort(key=lambda r: (r["row_key"], r["seq"]))
                    for row in rows:
                        found[row["row_key"]].append(row)
            if bucket is not None:
                for key in missing:
                    bucket[key] = [dict(r) for r in found[key]]
        return found

    def load_all(self, without: tuple[str, ...] = ()) -> Rows:
        if not self.db_path.is_file():
            return Rows.empty()
        with self.reading():
            return Rows({table: self.hydrated_dicts(table, VIEW[table].select(VIEW[table].uid, *cols(table))) for table in TABLE_ORDER if table not in without})

    def chunks(self, ids: Collection[str]) -> list[dict[str, Any]]:
        return [dict(r, score=0.0, by_title=False) for r in self.by_id("chunk", ids)]

    def _assemble_nodes_by_uids(
        self,
        conn: sqlite3.Connection,
        node_uids: Collection[int],
        uid_to_id: dict[int, str] | None = None,
    ) -> list[dict[str, Any]]:
        if not node_uids:
            return []
        sorted_uids = sorted(set(node_uids))
        hits, missing = self._cache_get_many("node", "uid", sorted_uids)
        if missing:
            from gungye_wiki.adapters.store.subtypes import hydrate

            names = stored_columns("node")
            raw_rows = ask_in_cached(conn, "node", ("uid", *names), "uid", missing)
            uid_rows = [(int(u), dict(zip(names, vals))) for u, *vals in raw_rows]
            if uid_rows:
                hydrate(conn, "node", uid_rows)
                ordered_pairs = [(u, _ordered("node", r)) for u, r in uid_rows]
                self._cache_put_many("node", "uid", ordered_pairs)
                self._cache_put_many("node", "id", ((str(r["id"]), r) for _, r in ordered_pairs))
                for u, r in ordered_pairs:
                    hits[u] = dict(r)
        if uid_to_id is not None:
            for u, r in hits.items():
                uid_to_id[u] = str(r["id"])
        out = list(hits.values())
        out.sort(key=lambda r: r["id"])
        return out

    def _assemble_edges(
        self,
        conn: sqlite3.Connection,
        edge_uids: Collection[int],
        uid_to_id: dict[int, str],
    ) -> list[dict[str, Any]]:
        if not edge_uids:
            return []
        sorted_uids = sorted(set(edge_uids))
        hits, missing = self._cache_get_many("edge", "uid", sorted_uids)
        if missing:
            from gungye_wiki.adapters.store.subtypes import hydrate

            raw_edges = ask_in_cached(conn, "edge_row", ("uid", "src", "rel", "dst", "origin", "confidence"), "uid", missing)
            need_nodes = sorted({int(u) for _, s, _, d, _, _ in raw_edges for u in (s, d) if int(u) not in uid_to_id})
            if need_nodes:
                for u, nid in ask_in_cached(conn, "node", ("uid", "id"), "uid", need_nodes):
                    uid_to_id[int(u)] = str(nid)
            uid_rows = [
                (int(euid), {"src": uid_to_id[int(s)], "rel": str(r), "dst": uid_to_id[int(d)], "origin": str(o), "confidence": str(c)})
                for euid, s, r, d, o, c in raw_edges
            ]
            if uid_rows:
                hydrate(conn, "edge", uid_rows)
                ordered_pairs: list[tuple[int, dict[str, Any]]] = []
                for u, r in uid_rows:
                    if r.get(VALUES) is None:
                        r.pop(VALUES, None)
                    ordered = _ordered("edge", r)
                    ordered_pairs.append((u, ordered))
                    hits[u] = dict(ordered)
                self._cache_put_many("edge", "uid", ordered_pairs)
        out = list(hits.values())
        out.sort(key=lambda r: (r["src"], r["rel"], r["dst"]))
        return out

    def edges_of(
        self,
        ids: list[str],
        rel: str | Collection[str] | None = None,
        direction: str = "both",
        depth: int = 1,
    ) -> list[dict[str, Any]]:
        """Edges reachable from `ids` without fetching or hydrating node rows."""
        if not self.db_path.is_file() or not ids:
            return []
        max_depth = min(max(depth, 0), 2)
        rels = _normalize_rels(rel)
        if max_depth <= 0 or (rels is not None and not rels):
            return []
        with self.reading(), self._read() as conn:
            _, edge_uids, uid_to_id = _walk_edge_uids(conn, ids, rels, direction, max_depth)
            return self._assemble_edges(conn, edge_uids, uid_to_id)

    def neighbours(
        self,
        ids: list[str],
        rel: str | Collection[str] | None = None,
        direction: str = "both",
        depth: int = 1,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        if not self.db_path.is_file() or not ids:
            return [], []
        max_depth = min(max(depth, 0), 2)
        rels = _normalize_rels(rel)
        with self.reading(), self._read() as conn:
            visited, edge_uids, uid_to_id = _walk_edge_uids(conn, ids, rels, direction, max_depth)
            nodes = self._assemble_nodes_by_uids(conn, visited, uid_to_id)
            edges = self._assemble_edges(conn, edge_uids, uid_to_id)
            return nodes, edges

    def by_id(self, table: str, ids: Collection[str]) -> list[dict[str, Any]]:
        col_name = {"node": "id", "chunk": "chunk_id"}[table]
        if not ids or not self.db_path.is_file():
            return []
        sorted_ids = sorted(set(ids))
        hits, missing = self._cache_get_many(table, "id", sorted_ids)
        if missing:
            if table == "node":
                from gungye_wiki.adapters.store.subtypes import hydrate

                names = stored_columns("node")
                with self._read() as conn:
                    raw_rows = ask_in_cached(conn, "node", ("uid", *names), "id", missing)
                    uid_rows = [(int(u), dict(zip(names, vals))) for u, *vals in raw_rows]
                    if uid_rows:
                        hydrate(conn, "node", uid_rows)
                        ordered_pairs = [(u, _ordered("node", r)) for u, r in uid_rows]
                        self._cache_put_many("node", "uid", ordered_pairs)
                        self._cache_put_many("node", "id", ((str(r["id"]), r) for _, r in ordered_pairs))
                        for _, r in ordered_pairs:
                            hits[str(r["id"])] = dict(r)
            else:
                vw = VIEW[table]
                key = CHUNK.chunk_id
                fetched = self.hydrated_dicts_chunked(table, missing, lambda chunk: vw.select(vw.uid, *cols(table)).where(key.in_(chunk)))
                self._cache_put_many(table, "id", ((str(r[col_name]), r) for r in fetched))
                for r in fetched:
                    hits[str(r[col_name])] = dict(r)
        out = list(hits.values())
        out.sort(key=lambda r: r[col_name])
        return out

    def passages_in(self, documents: Collection[tuple[str, str]]) -> list[dict[str, Any]]:
        of_source: dict[str, list[str]] = {}
        for source, document in sorted(documents):
            of_source.setdefault(source, []).append(document)
        if not self.db_path.is_file():
            return []
        query = CHUNK.select(CHUNK.uid, *cols("chunk")).join(CHUNK_LOCATOR, on=CHUNK_LOCATOR.chunk_uid == CHUNK.uid)
        with self.reading():
            out: list[dict[str, Any]] = []
            for source, names in of_source.items():
                rows = self.hydrated_dicts_chunked("chunk", names, lambda chunk: query.where(CHUNK.source == source, CHUNK_LOCATOR.doc_id.in_(chunk)))
                others = self.hydrated_dicts("chunk", query.where(CHUNK.source == source, CHUNK_LOCATOR.doc_id.is_null()))
                name_set = set(names)
                rows.extend(row for row in others if _in_documents(row, name_set))
                rows = list({row["chunk_id"]: row for row in rows}.values())
                rows.sort(key=lambda r: r["chunk_id"])
                out.extend(rows)
            return out

    def sources_read(self) -> list[dict[str, Any]]:
        if not self.db_path.is_file():
            return []
        source = VIEW["source"]
        passage = CHUNK.select(pw.SQL("1")).where(CHUNK.source == source.name)
        return self.dicts(source.select(source.name.alias("source")).where(pw.fn.EXISTS(passage)).order_by(source.name))

    def links_of(self, end: str, ids: Collection[str]) -> list[tuple[str, str, bool]]:
        if end not in ("chunk_id", "node_id"):
            raise ValueError(f"no end of a link: {end!r}")
        if not ids or not self.db_path.is_file():
            return []
        out: list[tuple[str, str, bool]] = []
        sorted_ids = sorted(set(ids))
        with self.reading(), self._read() as conn:
            for table in ("chunk_node", "chunk_node_rule"):
                pairs = ask_in_cached(conn, table, ("chunk_id", "node_id"), end, sorted_ids)
                pairs.sort()
                out += [(chunk, node, table == "chunk_node") for chunk, node in pairs]
        return out

    def terms_of(self, concept: str) -> list[dict[str, Any]]:
        term = VIEW["term"]
        return self.dicts(term.select(*cols("term")).where(term.concept == concept).order_by(term.term))

    def term_rules(self, words: Collection[str] | None = None) -> list[dict[str, str]]:
        """All of them, or those of these words."""
        if not self.db_path.is_file():
            return []
        query = TERM_RULE.select().order_by(TERM_RULE.term, TERM_RULE.node_id, TERM_RULE.rule_kind)
        try:
            if words is None:
                return self.dicts(query)
            with self._read() as conn:
                rows = dicts_in_cached(conn, "term_rule", ("term", "node_id", "rule_kind"), "term", sorted(set(words)))
            rows.sort(key=lambda r: (r["term"], r["node_id"], r["rule_kind"]))
            return rows
        except sqlite3.DatabaseError as exc:
            raise StoreUnreadableError(f"{self.db_path.name} cannot be read as a database of this program ({exc})") from exc

    def row_times(self, keys: Collection[str]) -> RowTimes:
        """The times of these rows: None for one without times, and no entry for one that is not in the store."""
        with self.reading():
            since = self.info("times_since")
            base = ITEM.select(ITEM.row_key, ROW_TIME.created_at, ROW_TIME.updated_at, ROW_TIME.elsewhere).join(ROW_TIME, pw.JOIN.LEFT_OUTER, on=ROW_TIME.uid == ITEM.uid)
            rows = self.pairs_chunked(sorted(set(keys)), lambda chunk: base.where(ITEM.row_key.in_(chunk)))
            return RowTimes(json.loads(since) if since else None, {
                key: None if elsewhere is None else [created, updated, bool(elsewhere)] for key, created, updated, elsewhere in rows})

    def fingerprint(self) -> str | None:
        if not self.db_path.is_file():
            return None
        try:
            return self.info("fingerprint")
        except sqlite3.Error:
            return None

    def integrity_check(self) -> list[str]:
        if not self.db_path.is_file():
            return ["store db missing"]
        with self._read() as conn:
            fk = conn.execute("PRAGMA foreign_key_check").fetchall()
            return [f"fk violation in {r[0]} rowid={r[1]} target={r[2]}" for r in fk]
