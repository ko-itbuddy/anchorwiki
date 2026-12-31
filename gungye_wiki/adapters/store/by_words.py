"""Reads by words, through the search tables."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import peewee as pw

from gungye_wiki.adapters.store.bigram import match_expr
from gungye_wiki.adapters.store.filtered import Filtered, id_chunks_of, left, paged, sqlite_sort_key
from gungye_wiki.adapters.store.read_models import CHUNK, CHUNK_FTS, CHUNK_FTS_KEY, CHUNK_NODE_RULE, NODE, NODE_FTS, NODE_FTS_KEY, NODE_SOURCE, SAID_FTS, VIEW, cols
from gungye_wiki.domain.filters import Page, Where


TITLE_WEIGHT = 3.0  # a word in a chunk's title counts this many times one in its body
_CHUNKS_FOUND = CHUNK_FTS.select(CHUNK_FTS_KEY.chunk_id).join(CHUNK_FTS_KEY, on=CHUNK_FTS_KEY.docid == CHUNK_FTS.rowid)


class ByWords(Filtered):
    def search_nodes(
        self, query_terms: list[str], types: list[str] | None = None, limit: int = 20, where: Where = Where(),
        page: Page | None = None, start: tuple[Any, str] | None = None,
    ) -> list[dict[str, Any]]:
        return self._search_rows("node_fts", query_terms, types, limit, where, page, start)

    def search_said(
        self, query_terms: list[str], types: list[str] | None = None, limit: int = 20, where: Where = Where()
    ) -> list[dict[str, Any]]:
        return self._search_rows("said_fts", query_terms, types, limit, where)

    def _search_rows(
        self, index: str, query_terms: list[str], types: list[str] | None, limit: int, where: Where,
        page: Page | None = None, start: tuple[Any, str] | None = None,
    ) -> list[dict[str, Any]]:
        if not self.db_path.is_file() or where.impossible:
            return []
        expr = match_expr(query_terms)
        if not expr:
            return []
        with self.reading():
            chunks = id_chunks_of(where, self._chunk_size())
            if not chunks:
                return []
            words = {"node_fts": NODE_FTS, "said_fts": SAID_FTS}[index]
            if len(chunks) == 1:
                query = words.select(NODE.uid, *cols("node"), words.bm25().alias("rank")).join(NODE_FTS_KEY, on=NODE_FTS_KEY.docid == words.rowid)
                query = query.join(NODE, on=NODE.id == NODE_FTS_KEY.id).where(words.match(expr), *([NODE.type.in_(types)] if types else []), *left(where, chunks[0]))
                query = paged(query, page, start) if page else query.order_by(pw.SQL("rank"), NODE.id)
                return [row | {"score": round(-row.pop("rank"), 6)} for row in self.hydrated_dicts("node", query.limit(limit))]
            rows_by_id: dict[str, dict[str, Any]] = {}
            for id_chunk in chunks:
                query = words.select(NODE.uid, *cols("node"), words.bm25().alias("rank")).join(NODE_FTS_KEY, on=NODE_FTS_KEY.docid == words.rowid)
                query = query.join(NODE, on=NODE.id == NODE_FTS_KEY.id).where(words.match(expr), *([NODE.type.in_(types)] if types else []), *left(where, id_chunk))
                query = paged(query, page, start) if page else query.order_by(pw.SQL("rank"), NODE.id)
                for row in self.hydrated_dicts("node", query.limit(limit)):
                    rows_by_id[str(row["id"])] = row
        found = list(rows_by_id.values())
        if page is not None:
            order = self.values(page.by, list(rows_by_id))
            non_null = [r for r in found if order.get(r["id"]) is not None]
            nulls = sorted((r for r in found if order.get(r["id"]) is None), key=lambda r: r["id"])
            non_null.sort(key=lambda r: r["id"])
            non_null.sort(key=lambda r: sqlite_sort_key(order[r["id"]]), reverse=page.desc)
            found = non_null + nulls
        else:
            found.sort(key=lambda r: (r["rank"], r["id"]))
        return [row | {"score": round(-row.pop("rank"), 6)} for row in found[:limit]]

    def search_chunks(self, query_terms: list[str], limit: int = 20, where: Where = Where()) -> list[dict[str, Any]]:
        if not self.db_path.is_file() or where.impossible:
            return []
        expr = match_expr(query_terms)
        if not expr:
            return []
        with self.reading():
            if where.passages:
                also: list[Any] = []
                if where.sources:
                    also.append(CHUNK.source.in_(list(where.sources)))
                if where.exclude_sources:
                    also.append(CHUNK.source.not_in(list(where.exclude_sources)))
                query = CHUNK_FTS.select(CHUNK.uid, *cols("chunk"), CHUNK_FTS.bm25(TITLE_WEIGHT, 1.0).alias("rank")).join(CHUNK_FTS_KEY, on=CHUNK_FTS_KEY.docid == CHUNK_FTS.rowid)
                query = query.join(CHUNK, on=CHUNK.chunk_id == CHUNK_FTS_KEY.chunk_id).where(CHUNK_FTS.match(expr), *also)
                found = self.hydrated_dicts("chunk", query.order_by(pw.SQL("rank"), CHUNK.chunk_id).limit(limit))
            elif left(where) or where.ids:
                chunks = id_chunks_of(where, self._chunk_size())
                if not chunks:
                    return []
                linked: set[str] = set()
                for id_chunk in chunks:
                    cond = left(where, id_chunk)
                    for link in (VIEW["chunk_node"], CHUNK_NODE_RULE):
                        linked.update(cid for cid, in self.pairs(link.select(link.chunk_id).join(NODE, on=NODE.id == link.node_id).where(*cond)))
                if not linked:
                    return []
                by_id: dict[str, dict[str, Any]] = {}
                for row in self.hydrated_dicts_chunked(
                    "chunk",
                    sorted(linked),
                    lambda chunk: (
                        CHUNK_FTS.select(CHUNK.uid, *cols("chunk"), CHUNK_FTS.bm25(TITLE_WEIGHT, 1.0).alias("rank"))
                        .join(CHUNK_FTS_KEY, on=CHUNK_FTS_KEY.docid == CHUNK_FTS.rowid)
                        .join(CHUNK, on=CHUNK.chunk_id == CHUNK_FTS_KEY.chunk_id)
                        .where(CHUNK_FTS.match(expr), CHUNK.chunk_id.in_(chunk))
                    ),
                ):
                    by_id[str(row["chunk_id"])] = row
                found = sorted(by_id.values(), key=lambda r: (r["rank"], r["chunk_id"]))[:limit]
            else:
                query = CHUNK_FTS.select(CHUNK.uid, *cols("chunk"), CHUNK_FTS.bm25(TITLE_WEIGHT, 1.0).alias("rank")).join(CHUNK_FTS_KEY, on=CHUNK_FTS_KEY.docid == CHUNK_FTS.rowid)
                query = query.join(CHUNK, on=CHUNK.chunk_id == CHUNK_FTS_KEY.chunk_id).where(CHUNK_FTS.match(expr))
                found = self.hydrated_dicts("chunk", query.order_by(pw.SQL("rank"), CHUNK.chunk_id).limit(limit))
            if not found:
                return []
            found_ids = [str(row["chunk_id"]) for row in found]
            told = {i for i, in self.pairs_chunked(found_ids, lambda chunk: _CHUNKS_FOUND.where(CHUNK_FTS.match(f"{{body}} : ({expr})"), CHUNK_FTS_KEY.chunk_id.in_(chunk)))}
        # `by_title`: only the heading above it holds a word
        return [row | {"score": round(-row.pop("rank"), 6), "by_title": row["chunk_id"] not in told} for row in found]

    def words_held(self, words: Sequence[Sequence[str]], sources: Sequence[str] = ()) -> dict[str, int]:
        """`chunk:<id>` or `node:<id>` -> how many of these words it holds; the spellings of one word count once. Without the texts."""
        held: dict[str, int] = {}
        if not self.db_path.is_file():
            return held
        chunks, nodes = _CHUNKS_FOUND, NODE_FTS.select(NODE_FTS_KEY.id).join(NODE_FTS_KEY, on=NODE_FTS_KEY.docid == NODE_FTS.rowid)
        if sources:
            chunks = chunks.where(CHUNK_FTS_KEY.chunk_id.in_(CHUNK.select(CHUNK.chunk_id).where(CHUNK.source.in_(list(sources)))))
            nodes = nodes.where(NODE_FTS_KEY.id.in_(NODE_SOURCE.select(NODE_SOURCE.node_id).where(NODE_SOURCE.source.in_(list(sources)))))
        with self.reading():
            for spellings in words:
                if expr := match_expr(list(spellings)):
                    for kind, index, query in (("chunk", CHUNK_FTS, chunks), ("node", NODE_FTS, nodes)):
                        for (name,) in self.pairs(query.where(index.match(expr))):
                            held[f"{kind}:{name}"] = held.get(f"{kind}:{name}", 0) + 1
        return held
