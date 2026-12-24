"""Reads by a name that a question holds: who is called so, and which concept is meant."""

from __future__ import annotations

import unicodedata
from collections.abc import Callable, Collection, Sequence
from typing import Any

import peewee as pw

from kagkit.adapters.store.bigram import alone, letters_of, match_expr, side_by_side
from kagkit.adapters.store.opened import Opened, among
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
    def holders(self, words: list[str], ids: list[str], said: bool = False, whole: bool = False) -> tuple[int, dict[str, tuple[int, set[str]]]]:
        out: dict[str, tuple[int, set[str]]] = {}
        if not self.db_path.is_file():
            return 0, out
        total = 0
        with self.reading():
            for name, index, keys, key in _SEARCHED:
                also = said and name == "node_fts"
                total += int(self.info(f"{name}_lines"))  # type: ignore[arg-type]  # without it the build is not whole
                docs = dict(self.pairs(keys.select(keys.docid, key).where(key.in_(among(ids))))) if ids else {}
                for word in words:
                    if not (expr := match_expr([word])):
                        continue
                    query = index.select(index.rowid).where(index.match(expr))
                    if also:
                        query = query | SAID_FTS.select(SAID_FTS.rowid).where(SAID_FTS.match(expr))
                    found = [doc for doc, in self.pairs(query)]
                    if whole and found and len(word) == 1 and "가" <= word <= "힣":
                        texts = self._texts(name, found, also)
                        own = alone(word, KOREAN_PARTICLES)
                        found = [d for d in found if own.search(unicodedata.normalize("NFC", texts.get(d, "")))]
                    count, holding = out.get(word, (0, set()))
                    out[word] = (count + len(found), holding | {docs[d] for d in found if d in docs})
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
                    letters = set().union(*map(letters_of, parts))
                    every = DOCUMENT_LETTERS.select(DOCUMENT_LETTERS.document).where(DOCUMENT_LETTERS.letters.in_(among(sorted(letters))))
                    every = every.group_by(DOCUMENT_LETTERS.document).having(pw.fn.COUNT(pw.SQL("*")) == len(letters))
                    lines = self.pairs(DOCUMENT.select(DOCUMENT.no, DOCUMENT.path).where(DOCUMENT.no.in_(every)))
                    paths |= {no: path for no, path in lines if all(p in path.lower() for p in parts)}
                there = {no: said for no, path in paths.items() if (said := written(path))}
                if not there:
                    continue
                passages = CHUNK_FTS_KEY.select(CHUNK_FTS_KEY.chunk_id, CHUNK_FTS_KEY.document).where(CHUNK_FTS_KEY.document.in_(among(there)))
                for chunk_id, no in self.pairs(passages.order_by(CHUNK_FTS_KEY.chunk_id)):
                    mine.setdefault(chunk_id, there[no])
        return out

    def sharing(self, pairs: Collection[str], least: int) -> list[tuple[str, int, int]]:
        if not self.db_path.is_file():
            return []
        with self.reading():
            count = pw.fn.COUNT(pw.SQL("*"))
            shared = WORD_PAIR.select(WORD_PAIR.no, count).where(WORD_PAIR.pair.in_(among(sorted(pairs))))
            both = dict(self.pairs(shared.group_by(WORD_PAIR.no).having(count >= least)))
            words = KNOWN_WORD.select(KNOWN_WORD.no, KNOWN_WORD.word, KNOWN_WORD.pairs).where(KNOWN_WORD.no.in_(among(both)))
            return [(word, held, both[no]) for no, word, held in self.pairs(words)]

    def _texts(self, index: str, found: list[int], said: bool) -> dict[int, str]:
        """What was indexed of each of these rows of a search table, which itself keeps no text."""
        if not found:
            return {}
        if index == "chunk_fts":
            chunks = CHUNK_FTS_KEY.select(CHUNK_FTS_KEY.docid, *cols("chunk")).join(CHUNK, on=CHUNK.chunk_id == CHUNK_FTS_KEY.chunk_id)
            return {r["docid"]: f"{chunk_title(r)}\n{r['text'] or ''}" for r in self.dicts(chunks.where(CHUNK_FTS_KEY.docid.in_(among(found))))}
        nodes = NODE_FTS_KEY.select(NODE_FTS_KEY.docid, NODE.id, NODE.label, NODE.summary).join(NODE, on=NODE.id == NODE_FTS_KEY.id)
        lines = self.pairs(nodes.where(NODE_FTS_KEY.docid.in_(among(found))))
        texts = {doc: f"{node_id_tokens(row)}\n{label}\n{summary}" for doc, row, label, summary in lines}
        docs_of = {row: doc for doc, row, _, _ in lines}
        link, term = VIEW["node_concept"], VIEW["term"]
        concepts = self.pairs(link.select(link.node_id, link.concept).where(link.node_id.in_(among(docs_of))))
        said_of = {concept: docs_of[row] for row, concept in concepts if concept.startswith(OWN_WORDS)}
        words = term.select(term.term, term.concept, term.confidence).where(term.concept.in_(among(said_of))).order_by(term.concept, term.term)
        for word, concept, confidence in self.pairs(words):
            if said or confidence == "confirmed":
                texts[said_of[concept]] += f"\n{word}"
        return texts

    def known_words(self, words: Collection[str]) -> dict[str, bool]:
        """Those of these words that name a concept (True) or only stand as a whole word in the id or the text of a row."""
        if not words or not self.db_path.is_file():
            return {}
        with self.reading():
            named = CONCEPT_NAME.select(CONCEPT_NAME.name).where(CONCEPT_NAME.name.in_(among(sorted(words))))
            known = {name for name, in self.pairs(named)}
            held = NODE_FTS.select(pw.SQL("1")).limit(1)
            return dict.fromkeys(known, True) | {w: False for w in set(words) - known if (e := match_expr([w], longer_from=len(w) + 1)) and self.pairs(held.where(NODE_FTS.match(e)))}

    def concepts_in(self, question: str) -> Rows:
        rows = Rows.empty()
        if not self.db_path.is_file():
            return rows
        with self.reading():
            names = may_be_named(question, int(self.info("longest_name") or 0))
            new = {c for c, in self.pairs(CONCEPT_NAME.select(CONCEPT_NAME.concept).where(CONCEPT_NAME.name.in_(among(sorted(names)))))}
            reached: set[str] = set()
            relations: dict[tuple[str, str, str], dict[str, Any]] = {}
            link = VIEW["concept_rel"]
            while new:  # synonyms both ways, and from the general thing to its kinds
                reached |= new
                these, new = among(sorted(new)), set()
                for end in ("src", "dst"):
                    for r in self.dicts(link.select(*cols("concept_rel")).where(getattr(link, end).in_(these))):
                        if r["rel"] == "synonym" or end == "dst" and r["rel"] == "isA":
                            relations[r["src"], r["rel"], r["dst"]] = r
                            new |= {r["src"], r["dst"]} - reached
            rows.set_table("concept_rel", list(relations.values()))
            for table, key in (("concept", "key"), ("term", "concept"), ("node_concept", "concept")):
                rows.set_table(table, self.dicts(VIEW[table].select(*cols(table)).where(getattr(VIEW[table], key).in_(among(sorted(reached))))))
        return rows

    def under_names(self, names: Collection[str]) -> list[dict[str, Any]]:
        if not names or not self.db_path.is_file():
            return []
        named = NODE_NAME.select(NODE_NAME.node_id).where(NODE_NAME.name.in_(among(sorted(names))))
        return self.dicts(NODE.select(*cols("node")).where(NODE.id.in_(named)).order_by(NODE.id))
