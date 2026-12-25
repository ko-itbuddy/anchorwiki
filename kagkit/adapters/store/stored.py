"""Reads of the stored rows as they are, and of the state of the file."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection
from typing import Any

import peewee as pw

from kagkit.adapters.store.opened import Opened, among, ask
from kagkit.adapters.store.read_models import CHUNK, CHUNK_NODE_RULE, ITEM, NODE, ROW_TIME, TERM_RULE, VIEW, cols
from kagkit.domain.model import TABLE_ORDER, Rows, StoreUnreadableError
from kagkit.domain.passages import document_of
from kagkit.domain.record_date import RowTimes


def passages_beside(conn: sqlite3.Connection, documents: Collection[tuple[str, str]]) -> list[dict[str, Any]]:
    """The id, source and place of every passage of these documents (source, document). Only a `doc_id` has an index: for a page, a
    paper or a file of code the passages of its source are looked through."""
    document_of_row = pw.fn.json_extract(CHUNK.locator_json, pw.SQL("'$.doc_id'"))  # written as in the index: SQLite uses it only then
    query = CHUNK.select(CHUNK.chunk_id, CHUNK.source, CHUNK.locator_json)
    found = []
    for source in sorted({source for source, _ in documents}):
        names = {document for of, document in documents if of == source}
        for condition in (document_of_row.in_(among(sorted(names))), document_of_row.is_null()):
            rows = (dict(zip(("chunk_id", "source", "locator_json"), row)) for row in ask(conn, query.where(CHUNK.source == source, condition)))
            found += [row for row in rows if document_of(row["locator_json"]) in names]
    return found


class Stored(Opened):
    def evidence(self, row_key: str) -> list[dict[str, Any]]:
        return self.evidence_of([row_key])[row_key]

    def evidence_of(self, row_keys: Collection[str]) -> dict[str, list[dict[str, Any]]]:
        found: dict[str, list[dict[str, Any]]] = {key: [] for key in row_keys}
        if not found or not self.db_path.is_file():
            return found
        held = VIEW["evidence"]
        for row in self.dicts(held.select(*cols("evidence")).where(held.row_key.in_(among(found))).order_by(held.row_key, held.seq)):
            found[row["row_key"]].append(row)
        return found

    def load_all(self, without: tuple[str, ...] = ()) -> Rows:
        if not self.db_path.is_file():
            return Rows.empty()
        with self.reading():
            return Rows({table: self.dicts(VIEW[table].select(*cols(table))) for table in TABLE_ORDER if table not in without})

    def chunks(self, ids: Collection[str]) -> list[dict[str, Any]]:
        query = CHUNK.select(*cols("chunk")).where(CHUNK.chunk_id.in_(among(sorted(ids)))).order_by(CHUNK.chunk_id)
        return [dict(r, score=0.0, by_title=False) for r in self.dicts(query)]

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
                    for er in self.dicts(edge.select(*cols("edge")).where(end.in_(among(ring)), *([edge.rel == rel] if rel else []))):
                        edges_seen[er["src"], er["rel"], er["dst"]] = er
                        further |= dict.fromkeys(nxt for nxt in (er["src"], er["dst"]) if nxt not in visited)
                visited |= further.keys()
                ring = list(further)

            return self.by_id("node", visited), [edges_seen[k] for k in sorted(edges_seen)]

    def by_id(self, table: str, ids: Collection[str]) -> list[dict[str, Any]]:
        key = {"node": NODE.id, "chunk": CHUNK.chunk_id}[table]
        if not ids or not self.db_path.is_file():
            return []
        return self.dicts(VIEW[table].select(*cols(table)).where(key.in_(among(sorted(ids)))).order_by(key))

    def passages_in(self, documents: Collection[tuple[str, str]]) -> list[dict[str, Any]]:
        of_source: dict[str, list[str]] = {}
        for source, document in sorted(documents):
            of_source.setdefault(source, []).append(document)
        if not self.db_path.is_file():
            return []
        document_of = pw.fn.json_extract(CHUNK.locator_json, pw.SQL("'$.doc_id'"))  # written as in the index: SQLite uses it only then
        query = CHUNK.select(*cols("chunk")).order_by(CHUNK.chunk_id)
        with self.reading():
            return [row for source, names in of_source.items() for row in self.dicts(query.where(CHUNK.source == source, document_of.in_(among(names))))]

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
        with self.reading():
            for table, link in (("chunk_node", VIEW["chunk_node"]), ("chunk_node_rule", CHUNK_NODE_RULE)):
                query = link.select(link.chunk_id, link.node_id).where(getattr(link, end).in_(among(sorted(ids))))
                out += [(chunk, node, table == "chunk_node") for chunk, node in self.pairs(query.order_by(link.chunk_id, link.node_id))]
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
            return self.dicts(query if words is None else query.where(TERM_RULE.term.in_(among(sorted(words)))))
        except sqlite3.DatabaseError as exc:
            raise StoreUnreadableError(f"{self.db_path.name} cannot be read as a database of this program ({exc})") from exc

    def chunk_node_rules(self) -> list[dict[str, str]]:
        if not self.db_path.is_file():
            return []
        return self.dicts(CHUNK_NODE_RULE.select().order_by(CHUNK_NODE_RULE.chunk_id, CHUNK_NODE_RULE.node_id))

    def row_times(self, keys: Collection[str]) -> RowTimes:
        """The times of these rows: None for one without times, and no entry for one that is not in the store."""
        with self.reading():
            since = self.info("times_since")
            query = ITEM.select(ITEM.row_key, ROW_TIME.created_at, ROW_TIME.updated_at, ROW_TIME.elsewhere)
            query = query.join(ROW_TIME, pw.JOIN.LEFT_OUTER, on=ROW_TIME.uid == ITEM.uid).where(ITEM.row_key.in_(among(sorted(keys))))
            return RowTimes(json.loads(since) if since else None, {
                key: None if elsewhere is None else [created, updated, bool(elsewhere)] for key, created, updated, elsewhere in self.pairs(query)})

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
