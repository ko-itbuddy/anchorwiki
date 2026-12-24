"""Reads by words, through the search tables."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from kagkit.adapters.store.bigram import match_expr
from kagkit.adapters.store.filtered import Filtered, _order_sql, _where_sql
from kagkit.domain.filters import Page, Where


TITLE_WEIGHT = 3.0  # a word in a chunk's title counts this many times one in its body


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
        with self._read() as conn:
            sql = (
                "SELECT n.id, n.type, n.label, n.summary, n.attrs_json, n.origin, n.confidence, "
                f"bm25({index}) AS rank "
                f"FROM {index} "
                f"JOIN node_fts_key k ON k.docid = {index}.rowid "
                "JOIN node n ON n.id = k.id "
                + ("LEFT JOIN node_attr v ON v.field = ? AND v.node_id = n.id " if page else "")
                + f"WHERE {index} MATCH ? "
            )
            params: list[Any] = [*([page.by] if page else []), expr]
            if types:
                placeholders = ", ".join("?" for _ in types)
                sql += f"AND n.type IN ({placeholders}) "
                params.extend(types)
            also, given = _where_sql(where)
            sql += also
            params.extend(given)
            then, order, values = _order_sql(page, start) if page else ("", "ORDER BY rank ASC, n.id ASC ", [])
            sql += f"{then}{order}LIMIT ?"
            params.extend(values)
            params.append(limit)
            rows = conn.execute(sql, params).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["score"] = round(-float(d.pop("rank")), 6)
                out.append(d)
            return out

    def search_chunks(self, query_terms: list[str], limit: int = 20, where: Where = Where()) -> list[dict[str, Any]]:
        if not self.db_path.is_file():
            return []
        expr = match_expr(query_terms)
        if not expr:
            return []
        also, given = _where_sql(where)
        if where.passages:
            also, given = (f"AND c.source IN ({', '.join('?' for _ in where.sources)}) " if where.sources else ""), [*where.sources]
        elif also:  # a passage is found for the rows it is linked to
            # Worked out once and not for each passage: in a KB of 129,000 rows that is 0.1 s and not 10.
            one = f"c.chunk_id IN (SELECT l.chunk_id FROM %s l JOIN node n ON n.id = l.node_id WHERE 1 {also})"
            also, given = f"AND ({one % 'chunk_node'} OR {one % 'chunk_node_rule'}) ", [*given, *given]
        with self._read() as conn:
            rows = conn.execute(
                "SELECT c.chunk_id, c.source, c.locator_json, c.anchor_json, c.parent_id, c.text, "
                f"bm25(chunk_fts, {TITLE_WEIGHT}, 1.0) AS rank "
                "FROM chunk_fts "
                "JOIN chunk_fts_key k ON k.docid = chunk_fts.rowid "
                "JOIN chunk c ON c.chunk_id = k.chunk_id "
                f"WHERE chunk_fts MATCH ? {also}"
                "ORDER BY rank ASC, c.chunk_id ASC LIMIT ?",
                (expr, *given, limit),
            ).fetchall()
            told = {
                r[0] for r in conn.execute(
                    "SELECT k.chunk_id FROM chunk_fts JOIN chunk_fts_key k ON k.docid = chunk_fts.rowid WHERE chunk_fts MATCH ?",
                    (f"{{body}} : ({expr})",))
            }
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["score"] = round(-float(d.pop("rank")), 6)
                d["by_title"] = d["chunk_id"] not in told  # only the heading above it holds a word
                out.append(d)
            return out

    def words_held(self, words: Sequence[Sequence[str]], sources: Sequence[str] = ()) -> dict[str, int]:
        """`chunk:<id>` or `node:<id>` -> how many of these words it holds; the spellings of one word count once. Without the texts."""
        held: dict[str, int] = {}
        if not self.db_path.is_file():
            return held
        marks = ", ".join("?" for _ in sources)
        searches = [
            "SELECT 'chunk:' || k.chunk_id FROM chunk_fts JOIN chunk_fts_key k ON k.docid = chunk_fts.rowid WHERE chunk_fts MATCH ?"
            + (f" AND k.chunk_id IN (SELECT chunk_id FROM chunk WHERE source IN ({marks}))" if sources else ""),
            "SELECT 'node:' || k.id FROM node_fts JOIN node_fts_key k ON k.docid = node_fts.rowid WHERE node_fts MATCH ?"
            + (f" AND k.id IN (SELECT node_id FROM node_source WHERE source IN ({marks}))" if sources else ""),
        ]
        with self._read() as conn:
            for spellings in words:
                if expr := match_expr(list(spellings)):
                    for search in searches:
                        for (key,) in conn.execute(search, (expr, *sources)):
                            held[key] = held.get(key, 0) + 1
        return held
