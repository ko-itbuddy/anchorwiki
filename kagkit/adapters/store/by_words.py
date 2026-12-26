"""Reads by words, through the search tables."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import peewee as pw

from kagkit.adapters.store.bigram import match_expr
from kagkit.adapters.store.filtered import Filtered, left, paged
from kagkit.adapters.store.opened import among
from kagkit.adapters.store.read_models import CHUNK, CHUNK_FTS, CHUNK_FTS_KEY, CHUNK_NODE_RULE, NODE, NODE_FTS, NODE_FTS_KEY, NODE_SOURCE, SAID_FTS, VIEW, cols
from kagkit.domain.filters import Page, Where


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
        if not self.db_path.is_file():
            return []
        expr = match_expr(query_terms)
        if not expr:
            return []
        words = {"node_fts": NODE_FTS, "said_fts": SAID_FTS}[index]
        query = words.select(*cols("node"), words.bm25().alias("rank")).join(NODE_FTS_KEY, on=NODE_FTS_KEY.docid == words.rowid)
        query = query.join(NODE, on=NODE.id == NODE_FTS_KEY.id).where(words.match(expr), *([NODE.type.in_(types)] if types else []), *left(where))
        query = paged(query, page, start) if page else query.order_by(pw.SQL("rank"), NODE.id)
        return [row | {"score": round(-row.pop("rank"), 6)} for row in self.dicts(query.limit(limit))]

    def search_chunks(self, query_terms: list[str], limit: int = 20, where: Where = Where()) -> list[dict[str, Any]]:
        if not self.db_path.is_file():
            return []
        expr = match_expr(query_terms)
        if not expr:
            return []
        also = left(where)
        if where.passages:
            also = [CHUNK.source.in_(list(where.sources))] if where.sources else []
        elif also:  # a passage is found for the rows it is linked to
            # Worked out once and not for each passage: in a KB of 129,000 rows that is 0.1 s and not 10.
            by_link, by_rule = (link.select(link.chunk_id).join(NODE, on=NODE.id == link.node_id).where(*also) for link in (VIEW["chunk_node"], CHUNK_NODE_RULE))
            also = [CHUNK.chunk_id.in_(by_link) | CHUNK.chunk_id.in_(by_rule)]
        query = CHUNK_FTS.select(*cols("chunk"), CHUNK_FTS.bm25(TITLE_WEIGHT, 1.0).alias("rank")).join(CHUNK_FTS_KEY, on=CHUNK_FTS_KEY.docid == CHUNK_FTS.rowid)
        query = query.join(CHUNK, on=CHUNK.chunk_id == CHUNK_FTS_KEY.chunk_id).where(CHUNK_FTS.match(expr), *also)
        with self.reading():
            found = self.dicts(query.order_by(pw.SQL("rank"), CHUNK.chunk_id).limit(limit))
            if not found:
                return []
            found_ids = [row["chunk_id"] for row in found]
            body_hits = _CHUNKS_FOUND.where(CHUNK_FTS.match(f"{{body}} : ({expr})"), CHUNK_FTS_KEY.chunk_id.in_(among(found_ids)))
            told = {i for i, in self.pairs(body_hits)}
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
