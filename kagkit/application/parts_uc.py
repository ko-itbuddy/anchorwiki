"""All passages for a question, not only the best ones: collected here, read elsewhere, part by part."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from kagkit.application.source_dates_uc import chunk_as_cited, date_citations
from kagkit.application.sources import own_sources, resolve_source
from kagkit.application.stated_links_uc import stated_links
from kagkit.application.view_uc import CheckedView, drift_of
from kagkit.domain.alignment import content_words, expand, strip_korean_particle, tokenize_question
from kagkit.domain.answer_schema import AnswerPacket, build_answer_packet
from kagkit.domain.filters import FilterError, Where
from kagkit.domain.pack_schema import Pack
from kagkit.domain.reading_parts import PASSAGES, Reading, split
from kagkit.domain.row_time import as_text
from kagkit.domain.source_date import IN_FORCE
from kagkit.ports.protocols import EvidenceAdapter, WorkspaceFS


@dataclass(frozen=True)
class Waiting:
    hold: int  # passages with a word of the question
    good: int  # those that are not shown and hold as many words of it as one that is

    def to_dict(self) -> dict[str, int]:
        return {"hold_a_word": self.hold, "not_shown_and_as_good": self.good}


@dataclass(frozen=True)
class Collected:
    reading: Reading
    every: bool  # all passages of the filter, and not only those with a word of the question
    hold: int  # passages with a word of the question
    total: int  # passages that the filter leaves
    changed: int  # passages that nobody may cite now, because their original is no longer as it was
    undated: int  # passages left out because nobody knows their date


def collect(
    fs: WorkspaceFS, pack: Pack, view: CheckedView, adapters: Mapping[str, EvidenceAdapter], now: datetime,
    *, kb_dir: str, question: str, where: Where = Where(), every: bool = False, use_alignment: bool = True,
) -> Collected:
    """Without a limit. Only passages whose original is as it was recorded, as in an answer."""
    if where and not where.fits_passages:
        raise FilterError("--in-parts reads passages: of the filters it takes --source and the dates")
    store = view.current
    rows = store.load_all(without=("evidence",))

    def asked(chunk: Mapping[str, Any]) -> bool:
        return not where.sources or chunk["source"] in where.sources

    chunks = [dict(c) for c in rows.table("chunk") if asked(c)]
    changed = sum(map(asked, view.full.load_all(without=("evidence",)).table("chunk"))) - len(chunks)
    undated = 0
    if where.times:
        sources = {str(s["name"]): resolve_source(s, kb_dir, fs) for s in own_sources(rows.table("source"))}
        when = date_citations((chunk_as_cited(c, sources) for c in chunks), pack, sources, adapters, now, drift_of(view))
        kept = []
        for c in chunks:
            found = when.get((c["chunk_id"], 0))
            yes, unknown = where.by_date(as_text(datetime.fromisoformat(found.at)) if found and found.at and found.meaning != IN_FORCE else None)
            if yes:
                kept.append(c)
            elif unknown:
                undated += 1
        chunks = kept
    terms = [w for spellings in _terms(question).values() for w in spellings] or tokenize_question(question)
    if use_alignment:
        terms += expand(question, rows, store.term_rules()).added
    hits = {c["chunk_id"] for c in store.search_chunks(terms, limit=-1, where=Where(sources=where.sources, passages=True))}
    holding = [c for c in chunks if c["chunk_id"] in hits]
    return Collected(split(question, chunks if every else holding), every, len(holding), len(chunks), changed, undated)


def _terms(question: str) -> dict[str, list[str]]:
    """Each word that says something -> how the question spells it. `the` and `what` stand in every passage."""
    says = content_words(question)
    typed = tokenize_question(question)
    return {word: [w for w in typed if w == word or strip_korean_particle(w) == word] or [word] for word in says}


def waiting(store: Any, question: str, where: Where, shown: Mapping[str, bool], all_weak: bool = False) -> Waiting | None:
    """What an answer with its few best passages does not show. `shown`: passage -> whether the answer calls it weak.

    A passage that was cut counts as good when it holds as many words of the question as the weakest one that is shown and
    not called weak; in an answer that is weak as a whole, as the weakest one shown. Only then is it worth to start other
    readers: a common word stands in half of a large knowledge base.
    """
    if where and (where.times or not where.fits_passages) or not hasattr(store, "words_held"):
        return None
    held = store.words_held(list(_terms(question).values()), where.sources)
    if len(held) <= PASSAGES:
        return None
    least = min((held.get(cid, 0) for cid, weak in shown.items() if all_weak or not weak), default=0)
    good = sum(n >= least for cid, n in held.items() if cid not in shown) if least else 0
    return Waiting(len(held), good)


def as_answer(
    fs: WorkspaceFS, pack: Pack, view: CheckedView, adapters: Mapping[str, EvidenceAdapter], now: datetime,
    *, kb_dir: str, kb_label: str, question: str, found: Sequence[Mapping[str, Any]], unverified_badge: str,
) -> AnswerPacket:
    """The passages that a reader chose, as the rows of an answer: source, place and version come from here and not from the reader."""
    rows = view.current.load_all(without=("evidence",))
    sources = {str(s["name"]): resolve_source(s, kb_dir, fs) for s in own_sources(rows.table("source"))}
    cited = [chunk_as_cited(c, sources) for c in found]
    drift = drift_of(view)
    return build_answer_packet(
        question=question, kb=kb_label, bundle={"read": {"kind": "chunks", "items": [dict(c) for c in found]}}, ev_by_key={},
        adapter_by_kind={kind: spec.adapter for kind, spec in pack.evidence_kinds.items()},
        source_kind_by_name={name: source.kind for name, source in sources.items()},
        stated_by_ev=stated_links(cited, rows.table("chunk"), drift),
        date_by_ev=date_citations(cited, pack, sources, adapters, now, drift),
        answered_at=now.isoformat(), unverified_badge=unverified_badge,
    )
