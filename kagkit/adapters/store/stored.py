"""Reads of the stored rows as they are, and of the state of the file."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection
from typing import Any

import peewee as pw

from kagkit.adapters.store.opened import CHUNK_SIZE, Opened, chunk_limit
from kagkit.adapters.store.read_models import CHUNK, CHUNK_LOCATOR, CHUNK_NODE_RULE, ITEM, NODE, ROW_TIME, TERM_RULE, VIEW, cols
from kagkit.domain.model import TABLE_ORDER, Rows, StoreUnreadableError
from kagkit.domain.passages import document_of
from kagkit.domain.record_date import RowTimes


def passages_beside(conn: sqlite3.Connection, documents: Collection[tuple[str, str]]) -> list[dict[str, Any]]:
    """The id, source and place of every passage of these documents (source, document) via indexed `chunk_locator`."""
    from kagkit.adapters.store.subtypes import hydrate

    found: list[dict[str, Any]] = []
    for source in sorted({source for source, _ in documents}):
        src_row = conn.execute("SELECT uid FROM source WHERE name = ?", (source,)).fetchone()
        if src_row is None:
            continue
        src_uid = int(src_row[0])
        names = sorted({document for of, document in documents if of == source})
        raw_rows: list[tuple[Any, ...]] = []
        for chunk in pw.chunked(names, chunk_limit(conn, CHUNK_SIZE)):
            marks = ", ".join("?" * len(chunk))
            raw_rows.extend(
                conn.execute(
                    f"SELECT c.uid, c.chunk_id FROM chunk_locator cl JOIN chunk_row c ON c.uid = cl.chunk_uid "
                    f"WHERE cl.doc_id IN ({marks}) AND c.source = ?",
                    [*chunk, src_uid],
                ).fetchall()
            )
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


class Stored(Opened):
    def evidence(self, row_key: str) -> list[dict[str, Any]]:
        return self.evidence_of([row_key])[row_key]

    def evidence_of(self, row_keys: Collection[str]) -> dict[str, list[dict[str, Any]]]:
        found: dict[str, list[dict[str, Any]]] = {key: [] for key in row_keys}
        if not found or not self.db_path.is_file():
            return found
        held = VIEW["evidence"]
        rows = self.hydrated_dicts_chunked("evidence", sorted(found), lambda chunk: held.select(held.uid, *cols("evidence")).where(held.row_key.in_(chunk)).order_by(held.row_key, held.seq))
        rows.sort(key=lambda r: (r["row_key"], r["seq"]))
        for row in rows:
            found[row["row_key"]].append(row)
        return found

    def load_all(self, without: tuple[str, ...] = ()) -> Rows:
        if not self.db_path.is_file():
            return Rows.empty()
        with self.reading():
            return Rows({table: self.hydrated_dicts(table, VIEW[table].select(VIEW[table].uid, *cols(table))) for table in TABLE_ORDER if table not in without})

    def chunks(self, ids: Collection[str]) -> list[dict[str, Any]]:
        rows = self.hydrated_dicts_chunked("chunk", sorted(set(ids)), lambda chunk: CHUNK.select(CHUNK.uid, *cols("chunk")).where(CHUNK.chunk_id.in_(chunk)).order_by(CHUNK.chunk_id))
        rows.sort(key=lambda r: r["chunk_id"])
        return [dict(r, score=0.0, by_title=False) for r in rows]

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
        with self.reading():
            visited: set[str] = set(ids)
            ring = list(dict.fromkeys(ids))  # the rows of one step; all their relations are read together
            edges_seen: dict[tuple[str, str, str], dict[str, Any]] = {}

            edge = VIEW["edge"]
            ends = [end for end, ways in ((edge.src, ("out", "both")), (edge.dst, ("in", "both"))) if direction in ways]
            for _ in range(max_depth):
                further: dict[str, None] = {}
                for end in ends if ring else ():
                    for er in self.hydrated_dicts_chunked("edge", ring, lambda chunk: edge.select(edge.uid, *cols("edge")).where(end.in_(chunk), *([edge.rel == rel] if rel else []))):
                        edges_seen[er["src"], er["rel"], er["dst"]] = er
                        further |= dict.fromkeys(nxt for nxt in (er["src"], er["dst"]) if nxt not in visited)
                visited |= further.keys()
                ring = list(further)

            return self.by_id("node", visited), [edges_seen[k] for k in sorted(edges_seen)]

    def by_id(self, table: str, ids: Collection[str]) -> list[dict[str, Any]]:
        key = {"node": NODE.id, "chunk": CHUNK.chunk_id}[table]
        col_name = "id" if table == "node" else "chunk_id"
        if not ids or not self.db_path.is_file():
            return []
        vw = VIEW[table]
        rows = self.hydrated_dicts_chunked(table, sorted(set(ids)), lambda chunk: vw.select(vw.uid, *cols(table)).where(key.in_(chunk)).order_by(key))
        rows.sort(key=lambda r: r[col_name])
        return rows

    def passages_in(self, documents: Collection[tuple[str, str]]) -> list[dict[str, Any]]:
        of_source: dict[str, list[str]] = {}
        for source, document in sorted(documents):
            of_source.setdefault(source, []).append(document)
        if not self.db_path.is_file():
            return []
        query = CHUNK.select(CHUNK.uid, *cols("chunk")).join(CHUNK_LOCATOR, on=CHUNK_LOCATOR.chunk_uid == CHUNK.uid).order_by(CHUNK.chunk_id)
        with self.reading():
            out: list[dict[str, Any]] = []
            for source, names in of_source.items():
                rows = self.hydrated_dicts_chunked("chunk", names, lambda chunk: query.where(CHUNK.source == source, CHUNK_LOCATOR.doc_id.in_(chunk)))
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
        with self.reading():
            for table, link in (("chunk_node", VIEW["chunk_node"]), ("chunk_node_rule", CHUNK_NODE_RULE)):
                pairs = self.pairs_chunked(sorted_ids, lambda chunk: link.select(link.chunk_id, link.node_id).where(getattr(link, end).in_(chunk)).order_by(link.chunk_id, link.node_id))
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
            rows = self.dicts_chunked(sorted(set(words)), lambda chunk: query.where(TERM_RULE.term.in_(chunk)))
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
