"""Reads by a name that a question holds: who is called so, and which concept is meant."""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Callable, Collection, Sequence
from typing import Any

import peewee as pw

from kagkit.adapters.store.bigram import alone, letters_of, match_expr, side_by_side
from kagkit.adapters.store.opened import Opened
from kagkit.adapters.store.read_models import (
    CHUNK, CHUNK_FTS, CHUNK_FTS_KEY, CONCEPT_NAME, DOCUMENT, DOCUMENT_LETTERS, KNOWN_WORD, NODE, NODE_FTS, NODE_FTS_KEY, NODE_NAME, SAID_FTS,
    VIEW, WORD_PAIR, cols,
)
from kagkit.domain.alignment import KOREAN_PARTICLES, OWN_WORDS, may_be_named
from kagkit.domain.derived import chunk_title, node_id_tokens
from kagkit.domain.model import Rows


FIRST_PARTS = 20  # of a joined name go into a search; more make its expression too deep
# The two search tables that a name is looked for in, each with the keys of its lines and the column of the id there.
_SEARCHED = (("node_fts", NODE_FTS, NODE_FTS_KEY, NODE_FTS_KEY.id), ("chunk_fts", CHUNK_FTS, CHUNK_FTS_KEY, CHUNK_FTS_KEY.chunk_id))


class ByName(Opened):
    def _db_stamp(self) -> tuple[int, int, int] | None:
        try:
            st = self.db_path.stat()
            return st.st_ino, st.st_size, st.st_mtime_ns
        except OSError:
            return None

    def _word_cache(self) -> tuple[dict[str, int], dict[tuple[str, str, bool, bool], tuple[int, ...]]]:
        stamp = self._db_stamp()
        held: tuple[tuple[int, int, int] | None, dict[str, int], dict[tuple[str, str, bool, bool], tuple[int, ...]]] | None = getattr(self, "_fts_hits", None)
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
        with self.reading():
            for name, index, keys, key in _SEARCHED:
                also = said and name == "node_fts"
                if name not in line_counts:
                    line_counts[name] = int(self.info(f"{name}_lines"))  # type: ignore[arg-type]  # without it the build is not whole
                total += line_counts[name]
                docs: dict[int, str] = dict(self.pairs_chunked(sorted(set(ids)), lambda chunk: keys.select(keys.docid, key).where(key.in_(chunk)))) if ids else {}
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
                    lines = self.pairs_chunked(matched_docs, lambda chunk: DOCUMENT.select(DOCUMENT.no, DOCUMENT.path).where(DOCUMENT.no.in_(chunk)))
                    paths |= {no: path for no, path in lines if all(p in path.lower() for p in parts)}
                there = {no: said for no, path in paths.items() if (said := written(path))}
                if not there:
                    continue
                passages = self.pairs_chunked(sorted(there), lambda chunk: CHUNK_FTS_KEY.select(CHUNK_FTS_KEY.chunk_id, CHUNK_FTS_KEY.document).where(CHUNK_FTS_KEY.document.in_(chunk)).order_by(CHUNK_FTS_KEY.chunk_id))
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
            rows = self.pairs_chunked(sorted(both), lambda chunk: KNOWN_WORD.select(KNOWN_WORD.no, KNOWN_WORD.word, KNOWN_WORD.pairs).where(KNOWN_WORD.no.in_(chunk)))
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
        link, term = VIEW["node_concept"], VIEW["term"]
        concepts = self.pairs_chunked(sorted(docs_of), lambda chunk: link.select(link.node_id, link.concept).where(link.node_id.in_(chunk)))
        said_of = {concept: docs_of[row] for row, concept in concepts if concept.startswith(OWN_WORDS)}
        words = self.pairs_chunked(sorted(said_of), lambda chunk: term.select(term.term, term.concept, term.confidence).where(term.concept.in_(chunk)).order_by(term.concept, term.term))
        words.sort(key=lambda pair: (pair[1], pair[0]))
        for word, concept, confidence in words:
            if said or confidence == "confirmed":
                texts[said_of[concept]] += f"\n{word}"
        return texts

    def known_words(self, words: Collection[str]) -> dict[str, bool]:
        """Those of these words that name a concept (True) or only stand as a whole word in the id or the text of a row."""
        if not words or not self.db_path.is_file():
            return {}
        with self.reading():
            known = {name for name, in self.pairs_chunked(sorted(set(words)), lambda chunk: CONCEPT_NAME.select(CONCEPT_NAME.name).where(CONCEPT_NAME.name.in_(chunk)))}
            held = NODE_FTS.select(pw.SQL("1")).limit(1)
            return dict.fromkeys(known, True) | {w: False for w in set(words) - known if (e := match_expr([w], longer_from=len(w) + 1)) and self.pairs(held.where(NODE_FTS.match(e)))}

    def concepts_in(self, question: str) -> Rows:
        rows = Rows.empty()
        if not self.db_path.is_file():
            return rows
        with self.reading():
            names = may_be_named(question, int(self.info("longest_name") or 0))
            new = {c for c, in self.pairs_chunked(sorted(set(names)), lambda chunk: CONCEPT_NAME.select(CONCEPT_NAME.concept).where(CONCEPT_NAME.name.in_(chunk)))}
            reached: set[str] = set()
            relations: dict[tuple[str, str, str], dict[str, Any]] = {}
            link = VIEW["concept_rel"]
            while new:  # synonyms both ways, and from the general thing to its kinds
                reached |= new
                these, new = sorted(new), set()
                for end in ("src", "dst"):
                    for r in self.dicts_chunked(these, lambda chunk: link.select(*cols("concept_rel")).where(getattr(link, end).in_(chunk))):
                        if r["rel"] == "synonym" or end == "dst" and r["rel"] == "isA":
                            relations[r["src"], r["rel"], r["dst"]] = r
                            new |= {r["src"], r["dst"]} - reached
            rows.set_table("concept_rel", list(relations.values()))
            sorted_reached = sorted(reached)
            for table, key in (("concept", "key"), ("term", "concept"), ("node_concept", "concept")):
                vw = VIEW[table]
                rows.set_table(table, self.dicts_chunked(sorted_reached, lambda chunk: vw.select(*cols(table)).where(getattr(vw, key).in_(chunk))))
        return rows

    def under_names(self, names: Collection[str]) -> list[dict[str, Any]]:
        if not names or not self.db_path.is_file():
            return []
        with self.reading():
            ids = sorted({nid for nid, in self.pairs_chunked(sorted(set(names)), lambda chunk: NODE_NAME.select(NODE_NAME.node_id).where(NODE_NAME.name.in_(chunk)))})
            rows = self.hydrated_dicts_chunked("node", ids, lambda chunk: NODE.select(NODE.uid, *cols("node")).where(NODE.id.in_(chunk)).order_by(NODE.id))
            rows.sort(key=lambda r: r["id"])
            return rows
