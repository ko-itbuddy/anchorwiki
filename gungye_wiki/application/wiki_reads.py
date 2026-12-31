"""What one question reads of a wiki, each row when it is asked for the first time, and what its searches found out so far."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from gungye_wiki.application.cut_files import _clean_detail, screened_drift
from gungye_wiki.application.findings import Found, read_ahead
from gungye_wiki.application.source_dates_uc import Cited, chunk_as_cited, date_citations
from gungye_wiki.domain.alignment import Named
from gungye_wiki.domain.decision import NOT_RECORDED, Standing, is_open, not_in_force
from gungye_wiki.domain.filters import STEP_TIMES, TIMES, Filtered, Where, fields_of
from gungye_wiki.domain.found_rows import QueryOutcome
from gungye_wiki.domain.model import Anchor, Drift, DriftStatus, Locator, Rows, Source
from gungye_wiki.domain.names import Name
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.personal_data import Settings, find_personal
from gungye_wiki.domain.pieces import new_personal_data
from gungye_wiki.domain.record_date import RecordDate
from gungye_wiki.domain.row_hash import format_row_key, row_key_for_row
from gungye_wiki.domain.row_time import as_text
from gungye_wiki.domain.source_date import IN_FORCE, SourceDate
from gungye_wiki.ports.protocols import Clock, EvidenceAdapter, KnowledgeStore

AT_FIRST = 1000  # of how many passages, best first, the dates are asked for before those of all others


def first_day(dates: Mapping[str, RecordDate], passage: Mapping[str, Any]) -> str | None:
    """When this passage was put in, None where nobody knows."""
    found = dates.get(row_key_for_row("chunk", dict(passage)))
    return found.first_recorded_at or None if found else None


class CitedEvidence(dict[str, list[dict[str, Any]]]):
    """Evidence rows by row key, read from the store when a row is cited."""

    def __init__(self, store: KnowledgeStore) -> None:
        super().__init__()
        self._store = store

    def get(self, key: str, default: Any = None) -> Any:
        if key not in self:
            self[key] = self._store.evidence(key)
        return self[key]

    def read(self, keys: Iterable[str]) -> None:
        """Read these together, before each of them is asked for."""
        if missing := {key for key in keys if key not in self}:
            self.update(self._store.evidence_of(missing))

    def read_for(self, results: Iterable[Mapping[str, Any]]) -> None:
        """The evidence of all rows and relations in these results of steps."""
        for data in results:
            items, relations = data.get("items", ()), data.get("edges", ())
            if data.get("kind") == "edges":
                items, relations = (), items
            if data.get("kind") in ("nodes", "graph", "edges"):
                self.read([*(format_row_key("node", (n["id"],)) for n in items), *(row_key_for_row("edge", e) for e in relations)])


class ById(Mapping[str, dict[str, Any]]):
    """Rows of "node" or "chunk" by their id, read from the store when they are asked for; `read` takes many at once."""

    def __init__(self, store: KnowledgeStore, table: str) -> None:
        self._store, self._table = store, table
        self._key = "id" if table == "node" else "chunk_id"
        self._found: dict[str, dict[str, Any] | None] = {}

    def read(self, ids: Iterable[str]) -> None:
        if new := {str(i) for i in ids if i not in self._found}:
            self._found |= dict.fromkeys(new) | {str(r[self._key]): r for r in self._store.by_id(self._table, new)}

    def of(self, ids: Collection[str]) -> dict[str, dict[str, Any]]:
        """Those of `ids` that there are."""
        self.read(ids)
        return {i: row for i in ids if (row := self._found[i]) is not None}

    def __getitem__(self, one: str) -> dict[str, Any]:
        self.read([one])
        if (row := self._found[one]) is None:
            raise KeyError(one)
        return row

    def in_hand(self) -> Collection[str]:
        """The ids that were asked for so far."""
        return self._found.keys()

    def __iter__(self) -> Iterator[str]:
        raise TypeError("a question reads the rows it needs, not all of them")

    def __len__(self) -> int:
        raise TypeError("a question reads the rows it needs, not all of them")


class Links:
    """Which passages and rows belong together, read from the store for those that are asked for.

    Dicts and not sets: these are walked, and a set has another order in every run. A link that review refuted does not come back because the text names the row.
    """

    def __init__(self, store: KnowledgeStore, refuted: Collection[str]) -> None:
        self._store, self._refuted = store, refuted
        self._read: dict[str, dict[str, dict[str, None]]] = {"chunk_id": {}, "node_id": {}}

    def rows_of(self, passages: Collection[str]) -> dict[str, dict[str, None]]:
        return self._of("chunk_id", passages)

    def passages_of(self, rows: Collection[str]) -> dict[str, dict[str, None]]:
        return self._of("node_id", rows)

    def _of(self, end: str, ids: Collection[str]) -> dict[str, dict[str, None]]:
        known = self._read[end]
        if new := {i for i in ids if i not in known}:
            known.update((i, {}) for i in new)
            links = [(p, r, None if recorded else row_key_for_row("chunk_node", {"chunk_id": p, "node_id": r})) for p, r, recorded in self._store.links_of(end, new)]
            if isinstance(self._refuted, Found):  # all at once: one by one is a read of the database for each link
                self._refuted.read(key for _, _, key in links if key is not None)
            for passage, row, key in links:
                if key is None or key not in self._refuted:
                    here, there = (passage, row) if end == "chunk_id" else (row, passage)
                    known[here][there] = None
        return {i: known[i] for i in ids}


@dataclass
class Wiki:
    """What a question asks: the store, the originals, and what a check of both has found before. `superseded` is None where none was made."""

    store: KnowledgeStore
    pack: Pack
    sources: Mapping[str, Source]
    adapters: Mapping[str, EvidenceAdapter]
    clock: Clock
    decisions: Mapping[str, Standing]
    refuted: Collection[str]
    superseded: Mapping[Cited, str] | None
    drift: Mapping[Cited, str]
    passage_dates: Callable[[Collection[str]], Mapping[str, RecordDate]] = lambda ids: {}  # row key of a passage -> since when it is here

    personal: Settings = field(default_factory=Settings)

    def personal_check(self, name: str, doc: str, content: str) -> list[tuple[str, str, int, str]]:
        if (name, doc) in self.personal.allowed or not find_personal(content, self.personal.patterns):
            return []
        stored = self.store.passages_in([(name, doc)]) if doc else []
        return new_personal_data(self.personal, name, doc, content, stored)

    def checked_drift(self, adapter: EvidenceAdapter, src: Source, loc: Locator, anchor: Anchor) -> Drift:
        try:
            found = adapter.is_current(src, loc, anchor)
            return screened_drift(loc.kind, adapter, src, loc, anchor, found, settings=self.personal,
                                  check=self.personal_check, detail_with_notice=True)[0]
        except (OSError, RuntimeError, KeyError, ValueError) as exc:
            if loc.kind in ("code", "kb"):
                raise
            return Drift(DriftStatus.UNCHECKED, _clean_detail(str(exc), self.personal.patterns))

    def __post_init__(self) -> None:
        self.nodes, self.passages = ById(self.store, "node"), ById(self.store, "chunk")
        self.evidence, self.links = CitedEvidence(self.store), Links(self.store, self.refuted)
        self._times: dict[str, tuple[set[str], dict[str, str]]] = {}

    def time_of(self, name: str, nid: str) -> str | None:
        """A time of a row; read together with those of the other rows in hand."""
        read, found = self._times.setdefault(name, (set(), {}))
        if nid not in read:
            new = {nid, *self.nodes.in_hand()} - read
            found.update(self.store.values(name, new))
            read.update(new)
        return found.get(nid)

    def value(self, row: Mapping[str, Any], name: str) -> Any:
        """A field as it stands now: a plan that asks for valid decisions must not get replaced ones."""
        if name in STEP_TIMES and "attrs_json" in row:
            return self.time_of(STEP_TIMES[name], str(row.get("id")))
        item = self.decisions.get(str(row.get("id"))) if name == "state" else None
        return not_in_force(item) or item["state"] if item else fields_of(row).get(name)

    def recorded(self, row: Mapping[str, Any], name: str) -> Any:
        """Like `value`, and nothing for a decision whose state nobody recorded."""
        if name in TIMES.values():
            return self.time_of(name, str(row.get("id")))
        found = self.value(row, name)
        return None if name == "state" and found == NOT_RECORDED else found

    def under(self, names: Collection[str]) -> dict[str, dict[str, Any]]:
        return self.nodes.of([str(n["id"]) for n in self.store.under_names(names)])

    def open_among(self, ids: Collection[str]) -> list[str]:
        """The open decisions among these ids."""
        return sorted(i for i in ids if is_open(self.decisions.get(i)))

    def read_newer(self, evidence: Iterable[Mapping[str, Any]]) -> None:
        """What is newer than each of these pieces of evidence, read together."""
        if self.superseded is not None:
            read_ahead(self.superseded, [(str(ev["row_key"]), int(ev["seq"])) for ev in evidence])

    def read_standing(self, ids: Collection[str]) -> None:
        """What `is_in_force` and the citations of these rows ask, read together."""
        keys = [format_row_key("node", (i,)) for i in ids]
        read_ahead(self.refuted, keys)
        self.evidence.read(keys)
        self.read_newer(ev for i in ids for ev in self.evidence_of(i))

    def evidence_of(self, nid: str) -> list[dict[str, Any]]:
        return self.evidence.get(format_row_key("node", (nid,)), [])

    def cited_by(self, rows: Iterable[str]) -> set[tuple[str, str]]:
        """(source, place) of everything that these rows rest on."""
        rows = list(rows)
        self.evidence.read(format_row_key("node", (i,)) for i in rows)
        return {(str(ev["source"]), str(ev["locator_json"])) for i in rows for ev in self.evidence_of(i)}

    def original(self, ev: Mapping[str, Any]) -> tuple[EvidenceAdapter | None, Source | None, Locator, Anchor]:
        """What reads the original of an evidence row, and where it stands there."""
        name = self.pack.adapter_of(ev["kind"])
        return self.adapters.get(name), self.sources.get(ev["source"]), Locator(name, json.loads(ev["locator_json"])), Anchor(name, json.loads(ev["anchor_json"]))

    def citation(self, ev: Mapping[str, Any]) -> str:
        """The place as a reader sees it, and the newer one that a check found for it."""
        adapter, src, loc, anchor = self.original(ev)
        if adapter is None:
            return f"{ev['source']}:{ev['locator_json']}"
        cite, new_cite = adapter.format(loc, anchor), ""
        if self.superseded is not None:
            new_cite = self.superseded.get((str(ev["row_key"]), int(ev["seq"])), "")
        elif src is not None and (drift := self.checked_drift(adapter, src, loc, anchor)).status == DriftStatus.SUPERSEDED and drift.new_anchor is not None:
            new_cite = adapter.format(drift.new_locator or loc, drift.new_anchor)
        return f"{cite} [superseded -> {new_cite}]" if new_cite else cite

    def place_of(self, passage: Mapping[str, Any]) -> str:
        """Where a passage stands; "" when nothing here reads its source."""
        adapter, _, loc, anchor = self.original(chunk_as_cited(passage, self.sources))
        return adapter.format(loc, anchor) if adapter else ""

    def adapter_of_source(self, name: str) -> str:
        return self.pack.adapter_of(self.sources[name].kind) if name in self.sources else ""

    def is_in_force(self, nid: str) -> bool:
        """Neither refuted nor resting on evidence that a newer version replaced."""
        if (key := format_row_key("node", (nid,))) in self.refuted:
            return False
        if self.superseded is not None:
            evs = self.evidence_of(nid)
            self.read_newer(evs)
            return not any((key, int(ev["seq"])) in self.superseded for ev in evs)
        places = map(self.original, self.evidence_of(nid))
        return not any(adapter and src and self.checked_drift(adapter, src, loc, anchor).status == DriftStatus.SUPERSEDED for adapter, src, loc, anchor in places)

    def dates_of(self, cited: Iterable[Mapping[str, Any]]) -> dict[Cited, SourceDate]:
        cited = list(cited)
        read_ahead(self.drift, [(str(ev["row_key"]), int(ev["seq"])) for ev in cited])
        return date_citations(cited, self.pack, self.sources, self.adapters, self.clock.now(), self.drift)


@dataclass
class Search:
    """One search of a plan, and what it asks of what it finds."""

    wiki: Wiki
    where: Where = Where()  # as it was asked, without the types that a search leaves out by itself
    types: list[str] | None = None
    limit: int = 0
    allowed: Collection[str] | None = None  # the rows that meet it; None without a filter
    filters: Mapping[str, Any] = field(default_factory=dict)  # the same for the store
    did: Filtered | None = None
    left: set[str] = field(default_factory=set)  # passages that it left out, because that cannot be told of them

    @property
    def free(self) -> bool:
        """The filter says something about passages too."""
        return bool(self.where) and self.where.fits_passages

    def note(self, **more: Any) -> None:
        """Add this to what the filter did, when there is one."""
        if self.did:
            self.did = replace(self.did, **more)

    def may(self, nid: str) -> bool:
        """Whether this row may be one of this search."""
        return (self.allowed is None or nid in self.allowed) and nid in self.wiki.nodes and (not self.types or self.wiki.nodes[nid]["type"] in self.types)

    def sift(self, found: Sequence[dict[str, Any]], at_hand: Collection[str] = ()) -> tuple[list[dict[str, Any]], set[str]]:
        """(the passages of `found` that meet the conditions, in their order; the ids of those of which that cannot be told).

        The rest do not meet them. The source is the passage's own. Everything else only a row has: a row that meets all of it
        and is linked to the passage, or, of the rows `at_hand`, cites it. A date a passage has too: where nothing else is
        asked, that of its text judges a passage that no such row holds.
        """
        only = self.where
        if not only:
            return list(found), set()
        own = [c for c in found if not only.sources or c["source"] in only.sources]
        rows_of = self.wiki.links.rows_of([c["chunk_id"] for c in own])
        asked = (*(nid for linked in rows_of.values() for nid in linked), *at_hand)
        self.wiki.nodes.read(nid for nid in asked if self.allowed is None or nid in self.allowed)
        cited = self.wiki.cited_by(filter(self.may, at_hand))
        meet = {c["chunk_id"] for c in own if (c["source"], c["locator_json"]) in cited or any(map(self.may, rows_of[c["chunk_id"]]))}
        others = [c for c in own if c["chunk_id"] not in meet]
        dated, blank = self._by_date(others, self.wiki.pack.max_rows - len(meet)) if only.fits_passages else ({}, {c["chunk_id"] for c in others})
        return [{**c, "unknown": dated[i]} if dated.get(i := c["chunk_id"]) else c for c in own if c["chunk_id"] in meet or c["chunk_id"] in dated], blank

    def _by_date(self, others: Sequence[dict[str, Any]], most: int) -> tuple[dict[str, list[str]], set[str]]:
        """(passage that its date lets through -> the dates that nobody knows of it, those of which that cannot be told)."""
        dated: dict[str, list[str]] = {}
        blank: set[str] = set()
        when: dict[Cited, SourceDate] = {}
        put_in: Mapping[str, RecordDate] = {}
        for n, c in enumerate(others):
            if self.where.times and n in (0, AT_FIRST):  # two steps and no more: each asks git again for every file that it touches
                if len(dated) >= most:
                    break
                these = others[:AT_FIRST] if n == 0 else others[AT_FIRST:]
                when = self.wiki.dates_of(chunk_as_cited(one, self.wiki.sources) for one in these) if self.where.asks(TIMES["updated"]) else {}
                put_in = self.wiki.passage_dates([one["chunk_id"] for one in these]) if self.where.asks(TIMES["created"]) else {}
            date = when.get((c["chunk_id"], 0))
            yes, unknown = self.where.by_date(as_text(datetime.fromisoformat(date.at)) if date and date.at and date.meaning != IN_FORCE else None, first_day(put_in, c))
            if yes:
                dated[c["chunk_id"]] = [name.removeprefix("@") for name in unknown]
            elif unknown:
                blank.add(c["chunk_id"])
        return dated, blank

    def best_of(self, terms: list[str], most: int, at_hand: Collection[str], of_source: Where) -> list[dict[str, Any]]:
        """The best `most` passages for these words that meet the conditions; of those, `most` of all, the ones left out are noted."""
        found = self.wiki.store.search_chunks(terms, limit=-1 if self.where else most, where=of_source)
        meet, blank = self.sift(found, at_hand)
        self.left.update(blank & {c["chunk_id"] for c in found[:most]})
        return meet[:most]


@dataclass
class SoFar:
    """What the steps of a plan found out, for the steps behind them and for the answer."""

    outcome: QueryOutcome
    searches: list[Search]  # the first is for a step behind no search: no row is known to meet anything
    results: dict[str, dict[str, Any]] = field(default_factory=dict)  # step -> what it found
    behind: dict[str, Search] = field(default_factory=dict)  # step -> the search behind it
    citations: dict[str, None] = field(default_factory=dict)
    searched: list[str] = field(default_factory=list)
    named: list[Named] = field(default_factory=list)
    concepts: list[Rows] = field(default_factory=list)  # what was read for each text that was searched for
    best: list[str] = field(default_factory=list)  # the best row in force of each search
    leads: dict[str, tuple[float, list[str]]] = field(default_factory=dict)  # row that only unreviewed everyday words lead to -> its fit, the words
    weak: set[str] = field(default_factory=set)  # rows and passages that hold too little to be an answer
    answers: set[str] = field(default_factory=set)  # what some search of this plan found to hold enough of its question
    same_heading: dict[str, list[str]] = field(default_factory=dict)  # passage found by its heading alone -> the others below that heading
    same_file: dict[str, int] = field(default_factory=dict)  # the last shown passage of a file -> how many more of that file answer too
    parts: dict[str, tuple[list[str], list[str]]] = field(default_factory=dict)  # weak row or passage -> the words of the question that it holds, and the others
    another: dict[str, str] = field(default_factory=dict)  # row or passage that writes a name of the question only inside a longer one -> that one
    exactly: set[str] = field(default_factory=set)  # those that write it by itself
    numbers: dict[str, Name] = field(default_factory=dict)  # that the question asks by
    linked_by: dict[str, set[str]] = field(default_factory=dict)  # passage -> the rows that brought it in
    left_out: set[str] = field(default_factory=set)  # matches that are not shown
    no_place: set[str] = field(default_factory=set)  # those of them that hold enough of the question
    called_left_out: set[str] = field(default_factory=set)
    edges_of_others: int = 0

    def found_how(self, key: str) -> dict[str, Any]:
        """Which words of the question a row holds and which not, and how many more its heading alone brought."""
        out: dict[str, Any] = {"same_heading": len(self.same_heading[key])} if key in self.same_heading else {}
        out |= {"same_file": self.same_file[key]} if key in self.same_file else {}
        holds, lacks = self.parts.get(key, ([], []))
        return {**out, "holds": holds, "lacks": lacks} if holds and lacks else out
