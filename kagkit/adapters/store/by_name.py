"""Reads by a name that a question holds: who is called so, and which concept is meant."""

from __future__ import annotations

import json
import sqlite3
import unicodedata
from collections.abc import Callable, Collection, Sequence
from typing import Any

from kagkit.adapters.store.bigram import alone, letters_of, match_expr, side_by_side
from kagkit.adapters.store.opened import Opened
from kagkit.domain.alignment import KOREAN_PARTICLES, OWN_WORDS, may_be_named
from kagkit.domain.derived import chunk_title, node_id_tokens
from kagkit.domain.model import TABLE_SPECS, Rows


FIRST_PARTS = 20  # of a joined name go into a search; more make its expression too deep


class ByName(Opened):
    def holders(self, words: list[str], ids: list[str], said: bool = False, whole: bool = False) -> tuple[int, dict[str, tuple[int, set[str]]]]:
        out: dict[str, tuple[int, set[str]]] = {}
        if not self.db_path.is_file():
            return 0, out
        wanted = json.dumps(ids)
        with self._read() as conn:
            total = 0
            for name, key, also in (("node_fts", "id", " UNION SELECT rowid FROM said_fts WHERE said_fts MATCH ?" if said else ""), ("chunk_fts", "chunk_id", "")):
                total += int(conn.execute("SELECT value FROM build_info WHERE key = ?", (f"{name}_lines",)).fetchone()[0])
                docs = {
                    r[0]: r[1] for r in conn.execute(
                        f"SELECT docid, {key} FROM {name}_key WHERE {key} IN (SELECT value FROM json_each(?))", (wanted,))
                }
                for word in words:
                    if not (expr := match_expr([word])):
                        continue
                    found = [r[0] for r in conn.execute(f"SELECT rowid FROM {name} WHERE {name} MATCH ?{also}", (expr, expr) if also else (expr,))]
                    if whole and found and len(word) == 1 and "가" <= word <= "힣":
                        texts = self._texts(conn, name, found, bool(also))
                        own = alone(word, KOREAN_PARTICLES)
                        found = [d for d in found if own.search(unicodedata.normalize("NFC", texts.get(d, "")))]
                    count, holding = out.get(word, (0, set()))
                    out[word] = (count + len(found), holding | {docs[d] for d in found if d in docs})
            return total, out

    def holding(self, asked: Sequence[tuple[Sequence[Sequence[str]], Callable[[str], str]]]) -> list[dict[str, str]]:
        out: list[dict[str, str]] = [{} for _ in asked]
        if not asked or not self.db_path.is_file():
            return out
        with self._read() as conn:
            for name, key in (("node_fts", "id"), ("chunk_fts", "chunk_id")):
                for (ways, written), mine in zip(asked, out):
                    expr = " OR ".join(side_by_side(parts[:FIRST_PARTS]) for parts in ways)  # `written` reads the whole name
                    found = {r[0]: r[1] for r in conn.execute(
                        f"SELECT k.docid, k.{key} FROM {name} JOIN {name}_key k ON k.docid = {name}.rowid WHERE {name} MATCH ?", (expr,))}
                    for doc, text in self._texts(conn, name, list(found), False).items():
                        if said := written(f"{found[doc]}\n{text}" if key == "id" else text):
                            mine[found[doc]] = said
            for (ways, written), mine in zip(asked, out):
                paths: dict[int, str] = {}
                for parts in ways:
                    letters = set().union(*map(letters_of, parts))
                    paths |= {r[0]: r[1] for r in conn.execute(
                        "SELECT no, path FROM document WHERE no IN (SELECT document FROM document_letters WHERE letters IN (SELECT value FROM json_each(?))"
                        " GROUP BY document HAVING count(*) = ?)", (json.dumps(sorted(letters)), len(letters)))
                        if all(p in r[1].lower() for p in parts)}
                there = {no: said for no, path in paths.items() if (said := written(path))}
                for chunk_id, no in conn.execute(
                    "SELECT chunk_id, document FROM chunk_fts_key WHERE document IN (SELECT value FROM json_each(?)) ORDER BY chunk_id", (json.dumps(list(there)),)):
                    mine.setdefault(chunk_id, there[no])
        return out

    def sharing(self, pairs: Collection[str], least: int) -> list[tuple[str, int, int]]:
        if not self.db_path.is_file():
            return []
        with self._read() as conn:
            both = {r[0]: r[1] for r in conn.execute(
                "SELECT no, count(*) FROM word_pair WHERE pair IN (SELECT value FROM json_each(?)) GROUP BY no HAVING count(*) >= ?",
                (json.dumps(sorted(pairs)), least))}
            return [(r["word"], r["pairs"], both[r["no"]]) for r in conn.execute(
                "SELECT no, word, pairs FROM known_word WHERE no IN (SELECT value FROM json_each(?))", (json.dumps(list(both)),))]

    @staticmethod
    def _texts(conn: sqlite3.Connection, index: str, found: list[int], said: bool) -> dict[int, str]:
        """What was indexed of each of these rows of a search table, which itself keeps no text."""
        these = " IN (SELECT value FROM json_each(?))"
        docs = json.dumps(found)
        if index == "chunk_fts":
            chunks = conn.execute(f"SELECT k.docid, c.* FROM chunk_fts_key k JOIN chunk c ON c.chunk_id = k.chunk_id WHERE k.docid{these}", (docs,))
            return {r["docid"]: f"{chunk_title(dict(r))}\n{r['text']}" for r in chunks}
        nodes = conn.execute(f"SELECT k.docid, n.id, n.label, n.summary FROM node_fts_key k JOIN node n ON n.id = k.id WHERE k.docid{these}", (docs,))
        texts = {r["docid"]: f"{node_id_tokens(r['id'])}\n{r['label']}\n{r['summary']}" for r in nodes}
        docs_of = {r["id"]: r["docid"] for r in conn.execute(f"SELECT docid, id FROM node_fts_key WHERE docid{these}", (docs,))}
        said_of = {r["concept"]: docs_of[r["node_id"]] for r in conn.execute(
            f"SELECT node_id, concept FROM node_concept WHERE node_id{these}", (json.dumps(list(docs_of)),)) if r["concept"].startswith(OWN_WORDS)}
        for r in conn.execute(f"SELECT term, concept, confidence FROM term WHERE concept{these} ORDER BY concept, term", (json.dumps(list(said_of)),)):
            if said or r["confidence"] == "confirmed":
                texts[said_of[r["concept"]]] += f"\n{r['term']}"
        return texts

    def known_words(self, words: Collection[str]) -> dict[str, bool]:
        """Those of these words that name a concept (True) or only stand as a whole word in the id or the text of a row."""
        if not words or not self.db_path.is_file():
            return {}
        with self._read() as conn:
            known = {r[0] for r in conn.execute("SELECT name FROM concept_name WHERE name IN (SELECT value FROM json_each(?))", (json.dumps(sorted(words)),))}
            held = "SELECT 1 FROM node_fts WHERE node_fts MATCH ? LIMIT 1"
            return dict.fromkeys(known, True) | {w: False for w in set(words) - known if (e := match_expr([w], longer_from=len(w) + 1)) and conn.execute(held, (e,)).fetchone()}

    def concepts_in(self, question: str) -> Rows:
        rows = Rows.empty()
        if not self.db_path.is_file():
            return rows
        among = "IN (SELECT value FROM json_each(?))"
        with self._read() as conn:
            longest = conn.execute("SELECT value FROM build_info WHERE key = 'longest_name'").fetchone()
            names = may_be_named(question, int(longest[0]) if longest else 0)
            new = {r[0] for r in conn.execute(f"SELECT concept FROM concept_name WHERE name {among}", (json.dumps(sorted(names)),))}
            reached: set[str] = set()
            relations: dict[tuple[str, str, str], dict[str, Any]] = {}
            while new:  # synonyms both ways, and from the general thing to its kinds
                reached |= new
                these, new = (json.dumps(sorted(new)),), set()
                for end in ("src", "dst"):
                    for r in conn.execute(f"SELECT src, rel, dst, evidence, confidence FROM concept_rel WHERE {end} {among}", these):
                        if r["rel"] == "synonym" or end == "dst" and r["rel"] == "isA":
                            relations[r["src"], r["rel"], r["dst"]] = dict(r)
                            new |= {r["src"], r["dst"]} - reached
            rows.set_table("concept_rel", list(relations.values()))
            for table, key in (("concept", "key"), ("term", "concept"), ("node_concept", "concept")):
                cols = ", ".join(f'"{c}"' for c in TABLE_SPECS[table][0])
                rows.set_table(table, [dict(r) for r in conn.execute(f"SELECT {cols} FROM {table} WHERE {key} {among}", (json.dumps(sorted(reached)),))])
        return rows

    def under_names(self, names: Collection[str]) -> list[dict[str, Any]]:
        if not names or not self.db_path.is_file():
            return []
        with self._read() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT id, type, label, summary, attrs_json, origin, confidence FROM node WHERE id IN"
                " (SELECT node_id FROM node_name WHERE name IN (SELECT value FROM json_each(?))) ORDER BY id", (json.dumps(sorted(names)),))]
