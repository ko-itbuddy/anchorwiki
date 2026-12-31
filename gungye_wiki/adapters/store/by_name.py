"""Reads by a name that a question holds: who is called so, and which concept is meant."""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Callable, Collection, Sequence
from typing import Any

import peewee as pw

from gungye_wiki.adapters.store.bigram import alone, letters_of, match_expr, side_by_side
from gungye_wiki.adapters.store.opened import Opened, _ordered, ask_in_cached, dicts_in_cached
from gungye_wiki.adapters.store.read_models import (
    CHUNK, CHUNK_FTS, CHUNK_FTS_KEY, DOCUMENT_LETTERS, NODE, NODE_FTS, NODE_FTS_KEY, SAID_FTS,
    WORD_PAIR, cols, stored_columns,
)
from gungye_wiki.domain.alignment import KOREAN_PARTICLES, OWN_WORDS, may_be_named, term_review_keys
from gungye_wiki.domain.derived import chunk_title, node_id_tokens
from gungye_wiki.domain.model import Rows


FIRST_PARTS = 20  # of a joined name go into a search; more make its expression too deep
# The two search tables that a name is looked for in, each with the keys of its lines and the column of the id there.
_SEARCHED = (("node_fts", NODE_FTS, NODE_FTS_KEY, NODE_FTS_KEY.id), ("chunk_fts", CHUNK_FTS, CHUNK_FTS_KEY, CHUNK_FTS_KEY.chunk_id))


class ByName(Opened):
    def _db_stamp(self) -> tuple[int, int, int, int] | None:
        try:
            st = self.db_path.stat()
            data_ver = self._shared_data_version if self._shared_data_version is not None else -1
            return st.st_ino, st.st_size, st.st_mtime_ns, data_ver
        except OSError:
            return None

    def _word_cache(self) -> tuple[dict[str, int], dict[tuple[str, str, bool, bool], tuple[int, ...]]]:
        stamp = self._db_stamp()
        held: tuple[tuple[int, int, int, int] | None, dict[str, int], dict[tuple[str, str, bool, bool], tuple[int, ...]]] | None = getattr(self, "_fts_hits", None)
        if held is None or held[0] != stamp:
            held = (stamp, {}, {})
            self._fts_hits = held
        return held[1], held[2]

    def holders(self, words: list[str], ids: list[str], said: bool = False, whole: bool = False) -> tuple[int, dict[str, tuple[int, set[str]]]]:
        out: dict[str, tuple[int, set[str]]] = {}
        if not self.db_path.is_file():
            return 0, out
        total = 0
        line_counts, hit_cache = self._word_cache()
        with self.reading(), self._read() as conn:
            for name, index, keys, key in _SEARCHED:
                key_tbl = f"{name}_key"
                key_col = "id" if name == "node_fts" else "chunk_id"
                also = said and name == "node_fts"
                if name not in line_counts:
                    line_counts[name] = int(self.info(f"{name}_lines"))  # type: ignore[arg-type]  # without it the build is not whole
                total += line_counts[name]
                docs: dict[int, str] = dict(ask_in_cached(conn, key_tbl, ("docid", key_col), key_col, sorted(set(ids)))) if ids else {}
                for word in words:
                    if not (expr := match_expr([word])):
                        continue
                    whole_key = bool(whole and len(word) == 1 and "가" <= word <= "힣")
                    ckey = (name, word, also, whole_key)
                    cached = hit_cache.get(ckey)
                    if cached is None:
                        query = index.select(index.rowid).where(index.match(expr))
                        if also:
                            query = query | SAID_FTS.select(SAID_FTS.rowid).where(SAID_FTS.match(expr))
                        found = [doc for doc, in self.pairs(query)]
                        if whole_key and found:
                            texts = self._texts(name, found, also)
                            own = alone(word, KOREAN_PARTICLES)
                            found = [d for d in found if own.search(unicodedata.normalize("NFC", texts.get(d, "")))]
                        cached = tuple(found)
                        hit_cache[ckey] = cached
                    count, holding = out.get(word, (0, set()))
                    out[word] = (count + len(cached), holding | {docs[d] for d in cached if d in docs})
        return total, out

    def holding(self, asked: Sequence[tuple[Sequence[Sequence[str]], Callable[[str], str]]]) -> list[dict[str, str]]:
        out: list[dict[str, str]] = [{} for _ in asked]
        if not asked or not self.db_path.is_file():
            return out
        with self.reading():
            for name, index, keys, key in _SEARCHED:
                for (ways, written), mine in zip(asked, out):
                    expr = " OR ".join(side_by_side(parts[:FIRST_PARTS]) for parts in ways)  # `written` reads the whole name
                    found = dict(self.pairs(index.select(keys.docid, key).join(keys, on=keys.docid == index.rowid).where(index.match(expr))))
                    for doc, text in self._texts(name, list(found), False).items():
                        if said := written(f"{found[doc]}\n{text}" if name == "node_fts" else text):
                            mine[found[doc]] = said
            for (ways, written), mine in zip(asked, out):
                paths: dict[int, str] = {}
                for parts in ways:
                    letters = sorted(set().union(*map(letters_of, parts)))
                    if not letters:
                        continue
                    doc_hits: Counter[int] = Counter()
                    for doc, cnt in self.pairs_chunked(
                        letters,
                        lambda chunk: DOCUMENT_LETTERS.select(DOCUMENT_LETTERS.document, pw.fn.COUNT(pw.SQL("*"))).where(DOCUMENT_LETTERS.letters.in_(chunk)).group_by(DOCUMENT_LETTERS.document),
                    ):
                        doc_hits[doc] += int(cnt)
                    matched_docs = sorted(doc for doc, cnt in doc_hits.items() if cnt == len(letters))
                    with self._read() as conn:
                        lines = ask_in_cached(conn, "document", ("no", "path"), "no", matched_docs)
                    paths |= {no: path for no, path in lines if all(p in path.lower() for p in parts)}
                there = {no: said for no, path in paths.items() if (said := written(path))}
                if not there:
                    continue
                with self._read() as conn:
                    passages = ask_in_cached(conn, "chunk_fts_key", ("chunk_id", "document"), "document", sorted(there))
                passages.sort(key=lambda pair: pair[0])
                for chunk_id, no in passages:
                    mine.setdefault(chunk_id, there[no])
        return out

    def sharing(self, pairs: Collection[str], least: int) -> list[tuple[str, int, int]]:
        if not self.db_path.is_file():
            return []
        with self.reading():
            count = pw.fn.COUNT(pw.SQL("*"))
            counts: Counter[int] = Counter()
            for no, cnt in self.pairs_chunked(
                sorted(set(pairs)),
                lambda chunk: WORD_PAIR.select(WORD_PAIR.no, count).where(WORD_PAIR.pair.in_(chunk)).group_by(WORD_PAIR.no),
            ):
                counts[no] += int(cnt)
            both = {no: cnt for no, cnt in counts.items() if cnt >= least}
            with self._read() as conn:
                rows = ask_in_cached(conn, "known_word", ("no", "word", "pairs"), "no", sorted(both))
            return [(word, held, both[no]) for no, word, held in rows]

    def _texts(self, index: str, found: list[int], said: bool) -> dict[int, str]:
        """What was indexed of each of these rows of a search table, which itself keeps no text."""
        if not found:
            return {}
        unique_found = sorted(set(found))
        if index == "chunk_fts":
            chunks = CHUNK_FTS_KEY.select(CHUNK_FTS_KEY.docid, CHUNK.uid, *cols("chunk")).join(CHUNK, on=CHUNK.chunk_id == CHUNK_FTS_KEY.chunk_id)
            return {r["docid"]: f"{chunk_title(r)}\n{r['text'] or ''}" for r in self.hydrated_dicts_chunked("chunk", unique_found, lambda chunk: chunks.where(CHUNK_FTS_KEY.docid.in_(chunk)))}
        nodes = NODE_FTS_KEY.select(NODE_FTS_KEY.docid, NODE.id, NODE.label, NODE.summary).join(NODE, on=NODE.id == NODE_FTS_KEY.id)
        lines = self.pairs_chunked(unique_found, lambda chunk: nodes.where(NODE_FTS_KEY.docid.in_(chunk)))
        texts = {doc: f"{node_id_tokens(row)}\n{label}\n{summary}" for doc, row, label, summary in lines}
        docs_of = {row: doc for doc, row, _, _ in lines}
        with self._read() as conn:
            concepts = ask_in_cached(conn, "node_concept", ("node_id", "concept"), "node_id", sorted(docs_of))
            said_of = {concept: docs_of[row] for row, concept in concepts if concept.startswith(OWN_WORDS)}
            words = ask_in_cached(conn, "term", ("term", "concept", "confidence"), "concept", sorted(said_of))
        words.sort(key=lambda pair: (pair[1], pair[0]))
        for word, concept, confidence in words:
            if said or confidence == "confirmed":
                texts[said_of[concept]] += f"\n{word}"
        return texts

    def known_words(self, words: Collection[str]) -> dict[str, bool]:
        """Those of these words that name a concept (True) or only stand as a whole word in the id or the text of a row."""
        if not words or not self.db_path.is_file():
            return {}
        with self.reading(), self._read() as conn:
            known = {name for name, in ask_in_cached(conn, "concept_name", ("name",), "name", sorted(set(words)))}
            held = NODE_FTS.select(pw.SQL("1")).limit(1)
            return dict.fromkeys(known, True) | {w: False for w in set(words) - known if (e := match_expr([w], longer_from=len(w) + 1)) and self.pairs(held.where(NODE_FTS.match(e)))}

    def concepts_in(self, question: str) -> Rows:
        rows = Rows.empty()
        if not self.db_path.is_file():
            return rows
        with self.reading(), self._read() as conn:
            names = may_be_named(question, int(self.info("longest_name") or 0))
            start_keys = sorted({c for c, in ask_in_cached(conn, "concept_name", ("concept",), "name", sorted(set(names)))})
            start_rows = ask_in_cached(conn, "concept", ("uid", "key"), "key", start_keys)
            new_uids = {int(u) for u, _ in start_rows}
            reached_uids: set[int] = set()
            rel_rows: dict[tuple[int, str, int], tuple[int, str, int, str, str]] = {}
            while new_uids:  # synonyms both ways, and from the general thing to its kinds
                reached_uids |= new_uids
                these, new_uids = sorted(new_uids), set()
                for end_col, allowed in (("src", ("synonym",)), ("dst", ("synonym", "isA"))):
                    for src_u, rel, dst_u, ev, conf in ask_in_cached(
                        conn,
                        "concept_rel_row",
                        ("src", "rel", "dst", "evidence", "confidence"),
                        end_col,
                        these,
                        extra_in=("rel", allowed),
                    ):
                        su, du, rk = int(src_u), int(dst_u), str(rel)
                        rel_rows[(su, rk, du)] = (su, rk, du, str(ev), str(conf))
                        for nxt in (su, du):
                            if nxt not in reached_uids:
                                new_uids.add(nxt)
            sorted_uids = sorted(reached_uids)
            c_names = stored_columns("concept")
            concepts_raw = ask_in_cached(conn, "concept", ("uid", *c_names), "uid", sorted_uids) if sorted_uids else []
            uid_to_key = {int(u): str(vals[0]) for u, *vals in concepts_raw}
            rows.set_table("concept", [dict(zip(c_names, vals)) for _, *vals in concepts_raw])
            rows.set_table(
                "concept_rel",
                [{"src": uid_to_key[s], "rel": r, "dst": uid_to_key[d], "evidence": ev, "confidence": conf} for s, r, d, ev, conf in rel_rows.values()],
            )
            sorted_reached = sorted(uid_to_key.values())
            for table, key in (("term", "concept"), ("node_concept", "concept")):
                rows.set_table(table, dicts_in_cached(conn, table, stored_columns(table), key, sorted_reached))
            rows.set_table("review", dicts_in_cached(conn, "review", stored_columns("review"), "row_key", term_review_keys(rows)))
        return rows

    def under_names(self, names: Collection[str]) -> list[dict[str, Any]]:
        if not names or not self.db_path.is_file():
            return []
        with self.reading(), self._read() as conn:
            ids = sorted({nid for nid, in ask_in_cached(conn, "node_name", ("node_id",), "name", sorted(set(names)))})
            if not ids:
                return []
            hits, missing = self._cache_get_many("node", "id", ids)
            if missing:
                from gungye_wiki.adapters.store.subtypes import hydrate

                col_names = stored_columns("node")
                raw_rows = ask_in_cached(conn, "node", ("uid", *col_names), "id", missing)
                uid_rows = [(int(u), dict(zip(col_names, vals))) for u, *vals in raw_rows]
                if uid_rows:
                    hydrate(conn, "node", uid_rows)
                    ordered_pairs = [(u, _ordered("node", r)) for u, r in uid_rows]
                    self._cache_put_many("node", "uid", ordered_pairs)
                    self._cache_put_many("node", "id", ((str(r["id"]), r) for _, r in ordered_pairs))
                    for _, r in ordered_pairs:
                        hits[str(r["id"])] = dict(r)
            out = list(hits.values())
            out.sort(key=lambda r: r["id"])
            return out
