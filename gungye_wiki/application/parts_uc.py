"""All passages for a question, not only the best ones: collected here, read elsewhere, part by part."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from gungye_wiki.application.passage_dates_uc import passage_dates
from gungye_wiki.application.wiki_reads import CitedEvidence, first_day
from gungye_wiki.application.source_dates_uc import chunk_as_cited, date_citations
from gungye_wiki.application.running_uc import beside_rows
from gungye_wiki.application.sources import all_but, own_sources, resolve_source
from gungye_wiki.application.stated_links_uc import documents_of, stated_links
from gungye_wiki.application.view_uc import CheckedView, dates_of, drift_of, query_view
from gungye_wiki.domain.alignment import content_words, expand, strip_korean_particle, tokenize_question
from gungye_wiki.domain.look_at import asks_what_to_look_at, boilerplate_words
from gungye_wiki.domain.answer_schema import AnswerPacket, build_answer_packet
from gungye_wiki.domain.decision import not_in_force
from gungye_wiki.domain.derived import is_searchable
from gungye_wiki.domain.filters import TIMES, FilterError, Page, Where
from gungye_wiki.domain.not_seen import MissingTexts
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.read_from import repository_names
from gungye_wiki.domain.reading_parts import PASSAGES, Item, Reading, split
from gungye_wiki.domain.redaction import mask_tree, mask_values
from gungye_wiki.domain.row_hash import format_row_key, parse_row_key
from gungye_wiki.domain.row_time import as_text
from gungye_wiki.domain.source_date import IN_FORCE
from gungye_wiki.ports.protocols import Clock, DumpCodec, EvidenceAdapter, WorkspaceFS
from gungye_wiki.ports.running_branch import FilesOnBranch


@dataclass(frozen=True)
class Waiting:
    hold: int  # passages and written facts with a word of the question
    cut: int  # those of them that the answer does not show
    every_word: int  # those of the cut that hold every word of the question, when it has more than one

    def to_dict(self) -> dict[str, int]:
        return {"hold_a_word": self.hold, "not_shown": self.cut, "not_shown_with_every_word": self.every_word}


@dataclass(frozen=True)
class Collected:
    reading: Reading
    every: bool  # all that the filter leaves, and not only what holds a word of the question
    hold: int  # passages with a word of the question
    total: int  # passages that the filter leaves
    facts_hold: int  # the same two of the written facts
    facts_total: int
    changed: int  # passages and facts that nobody may cite now, because their original is no longer as it was
    undated: int  # those left out because nobody knows their date
    missing: MissingTexts = MissingTexts()  # passages that nobody can read here; they are in no count above


def collect(
    fs: WorkspaceFS, codec: DumpCodec, pack: Pack, view: CheckedView, adapters: Mapping[str, EvidenceAdapter], now: datetime,
    *, kb_dir: str, dump_dir: str, question: str, where: Where = Where(), every: bool = False, use_alignment: bool = True,
) -> Collected:
    """Without a limit, and only what an answer may show: nothing refuted or deleted, and nothing whose original has changed."""
    if where and not where.fits_passages:
        raise FilterError("--in-parts reads passages and written facts: of the filters it takes --source and the dates")
    store = view.current
    rows = store.load_all(without=all_but("source", "chunk", "node"))

    def asked(chunk: Mapping[str, Any]) -> bool:
        return not where.sources or chunk["source"] in where.sources

    current = [dict(c) for c in rows.table("chunk") if asked(c)]
    changed = sum(map(asked, view.full.load_all(without=all_but("chunk")).table("chunk"))) - len(current)
    chunks = [c for c in current if c["text"] is not None]  # nobody can read the others here
    undated = 0
    if where.times:
        sources = {str(s["name"]): resolve_source(s, kb_dir, fs) for s in own_sources(rows.table("source"))}
        by_original, by_entry = where.asks(TIMES["updated"]), where.asks(TIMES["created"])
        when = date_citations((chunk_as_cited(c, sources) for c in chunks), pack, sources, adapters, now, drift_of(view)) if by_original else {}
        put_in = passage_dates(codec, dump_dir, [c["chunk_id"] for c in chunks], now) if by_entry else {}
        kept = []
        for c in chunks:
            found = when.get((c["chunk_id"], 0))
            yes, unknown = where.by_date(as_text(datetime.fromisoformat(found.at)) if found and found.at and found.meaning != IN_FORCE else None, first_day(put_in, c))
            if yes:
                kept.append(c)
            elif unknown:
                undated += 1
        chunks = kept
    terms = [w for spellings in _terms(question).values() for w in spellings] or tokenize_question(question)
    if use_alignment:
        terms += expand(question, store.concepts_in(question), store.term_rules).added
    hits = {c["chunk_id"] for c in store.search_chunks(terms, limit=-1, where=Where(sources=where.sources, passages=True))}
    holding = [c for c in chunks if c["chunk_id"] in hits]
    facts = {n["id"]: n for n in rows.table("node") if is_searchable(n, pack)}
    everything = {n["id"] for n in view.full.load_all(without=all_but("node")).table("node") if is_searchable(n, pack)}
    if where:
        dated, every_date = store.matching(where), store.matching(replace(where, include_unknown=True))
        undated += len(every_date & set(facts) - dated)
        everything &= view.full.matching(Where(sources=where.sources))
        changed += len(everything - set(facts))
        facts = {i: n for i, n in facts.items() if i in dated}
    else:
        changed += len(everything - set(facts))
    named = {n["id"] for n in store.search_nodes(terms, limit=-1, where=where)}
    said = [n for i, n in facts.items() if i in named]
    chosen = list(facts.values()) if every else said
    view.decisions.read(n["id"] for n in chosen)
    items = [*(_fact(n, view) for n in chosen), *(_passage(c) for c in (chunks if every else holding))]
    return Collected(split(question, items), every, len(holding), len(chunks), len(said), len(facts), changed, undated)


def _passage(chunk: Mapping[str, Any]) -> Item:
    row = mask_tree(dict(chunk))  # before anything is made of it: a part, its id and the answer all come from the item
    return Item(f"chunk:{chunk['chunk_id']}", str(row["text"]), row)


def _fact(node: Mapping[str, Any], view: CheckedView) -> Item:
    row = mask_tree(dict(node))
    decision = view.decisions.get(node["id"])
    state = [f"state: {not_in_force(decision) or decision['state']}"] if decision else []
    about = ["written fact", str(row["type"]), *state, "confirmed" if node["confidence"] == "confirmed" else "nobody has reviewed it"]
    return Item(format_row_key("node", (node["id"],)), "\n".join(filter(None, (str(row["label"] or ""), str(row["summary"] or "")))), row, ", ".join(about))


def _terms(question: str) -> dict[str, list[str]]:
    """Each word that says something -> how the question spells it. `the` and `what` stand in every passage."""
    says = content_words(question)
    if asks_what_to_look_at(question):
        drop = boilerplate_words()
        kept = [w for w in says if w.lower() not in drop]
        if kept:
            says = kept
    typed = tokenize_question(question)
    return {word: [w for w in typed if w == word or strip_korean_particle(w) == word] or [word] for word in says}


def waiting(store: Any, question: str, where: Where, shown: Collection[str]) -> Waiting | None:
    """What an answer with its few best passages and facts does not show. `shown`: keys as in `Item`.

    A common word stands in half of a large knowledge base, so most of what is cut is no loss for a question about one
    thing. What holds every word of the question is another matter. Whether somebody wants all of something, no count of
    words can tell: that is left to whoever reads the question.
    """
    if where and (where.times or not where.fits_passages) or not hasattr(store, "words_held"):
        return None
    words = _terms(question)
    held = store.words_held(list(words.values()), where.sources)
    if len(held) <= PASSAGES:
        return None
    cut = [n for key, n in held.items() if key not in shown]
    return Waiting(len(held), len(cut), sum(n == len(words) for n in cut) if len(words) > 1 else 0)


def as_answer(
    fs: WorkspaceFS, codec: DumpCodec, clock: Clock, pack: Pack, view: CheckedView, adapters: Mapping[str, EvidenceAdapter], now: datetime,
    *, kb_dir: str, dump_dir: str, kb_label: str, question: str, found: Sequence[Item], unverified_badge: str,
    files_on: FilesOnBranch | None = None,  # None: nothing is compared with a running branch
) -> AnswerPacket:
    """What a reader chose, as the rows of an answer: source, place, state and version come from here and not from the reader."""
    rows = view.current.load_all(without=all_but("source"))
    sources = {str(s["name"]): resolve_source(s, kb_dir, fs) for s in own_sources(rows.table("source"))}
    sources |= {mask_values(name): source for name, source in sources.items()}  # an item has the name as it may be shown
    chunks = [dict(i.row) for i in found if not i.is_fact]
    ids = frozenset(parse_row_key(i.key)[1][0] for i in found if i.is_fact)
    bundle: dict[str, Any] = {"read": {"kind": "chunks", "items": chunks}}
    if ids:  # listed as any answer lists them, so that a fact has the same marks here
        listed = query_view(fs, codec, clock, pack, dict(adapters), view, kb_dir=kb_dir, dump_dir=dump_dir, where=Where(ids=(ids,)), page=Page(limit=len(ids))).outcome
        bundle |= {name: data for name, data in listed.bundle.items() if data.get("kind") == "nodes"}
    evidence = CitedEvidence(view.current)
    keys = [format_row_key("node", (i,)) for i in sorted(ids)]
    cited = [*(chunk_as_cited(c, sources) for c in chunks), *(ev for key in keys for ev in evidence.get(key, []))]
    drift = drift_of(view)
    return build_answer_packet(
        question=question, kb=kb_label, bundle=bundle, ev_by_key=evidence, decisions=view.decisions,
        record_by_key=dates_of(view, codec, dump_dir, keys, now) | passage_dates(codec, dump_dir, [c["chunk_id"] for c in chunks], now),
        adapter_by_kind={kind: spec.adapter for kind, spec in pack.evidence_kinds.items()},
        source_kind_by_name={name: source.kind for name, source in sources.items()},
        repositories=repository_names(source.to_row() for source in sources.values()),
        stated_by_ev=stated_links(cited, view.current.passages_in(documents_of(cited)), drift),
        date_by_ev=date_citations(cited, pack, sources, adapters, now, drift),
        answered_at=now.isoformat(), unverified_badge=unverified_badge,
        running_by_ev=beside_rows(cited, sources, pack, files_on).told,
    )
