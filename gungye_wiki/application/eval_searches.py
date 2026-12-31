"""What `query.py --quick` and `--global` show for a question of a set, in a form that can be scored."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from gungye_wiki.application.findings import Found, Made
from gungye_wiki.application.source_dates_uc import chunk_as_cited
from gungye_wiki.application.view_uc import CheckedView
from gungye_wiki.application.wide_uc import search_wide
from gungye_wiki.application.words_first_uc import ROWS_OF_A_PLACE, cited_by, search_words, to_show_beside
from gungye_wiki.domain.model import Anchor, Locator, Source
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.shown_groups import StoredGroups
from gungye_wiki.ports.protocols import EvidenceAdapter, KnowledgeStore

USUAL, QUICK, GLOBAL = "usual", "quick", "global"


@dataclass(frozen=True)
class Shown:
    """What a search shows, from the first place on."""

    rows: Sequence[Collection[str]]  # of each place
    cited: Sequence[str]  # the citations of each place, and behind these of each passage
    leads: Collection[str] = ()
    kind: str = "unrelated"  # what the rows are when nothing was the right answer


@dataclass(frozen=True)
class SubjectSearch:
    """One of the two searches that list places, asked without a word or a SELECT of the caller."""

    name: str  # QUICK or GLOBAL
    pack: Pack
    grouper: str
    groups: StoredGroups | None
    match: Callable[..., str]
    adapters: Mapping[str, EvidenceAdapter]
    sources: Mapping[str, Source]
    superseded: Mapping[tuple[str, int], str]

    def __call__(self, store: KnowledgeStore, question: str, limit: int) -> Shown:
        view = _unchecked(store, self.groups)
        if self.name == GLOBAL:
            wide = search_wide(view, self.pack, self.grouper, question, (), None, include_stale=False, limit=limit)
            places = [place.rows[:ROWS_OF_A_PLACE] for place in wide.places]
            return Shown(places, [self._citations(store.evidence_of(rows)) for rows in map(_keys, places)])
        quick = search_words(view, self.pack, question, (), self.match, include_stale=False)
        places = [ids[:ROWS_OF_A_PLACE] for _, ids in quick.places[:limit]]
        evidence = [store.evidence_of(_keys(rows)) for rows in places]
        beside = to_show_beside(quick, *cited_by(held for one in evidence for held in one.values()), limit, bool(places))
        passages = [self._citations({"": [chunk_as_cited(c, self.sources)]}) for c in beside]
        return Shown(places, [*map(self._citations, evidence), *passages])

    def _citations(self, evidence: Mapping[str, Iterable[Mapping[str, Any]]]) -> str:
        return "\n".join(self._citation(ev) for held in evidence.values() for ev in held)

    def _citation(self, ev: Mapping[str, Any]) -> str:
        if not (adapter := self.adapters.get(name := self.pack.adapter_of(ev["kind"]))):
            return f"{ev['source']}:{ev['locator_json']}"
        said = adapter.format(Locator(name, json.loads(ev["locator_json"])), Anchor(name, json.loads(ev["anchor_json"])))
        return f"{said} {self.superseded.get((str(ev['row_key']), int(ev['seq'])), '')}".rstrip()


def _keys(ids: Iterable[str]) -> list[str]:
    return [f"node:{i}" for i in ids]


class _NothingFound:
    def write_findings(self, found: Iterable[tuple[str, str, Any]]) -> None:
        raise TypeError("nothing is noted here")

    def findings(self, kind: str, keys: Collection[str] | None = None) -> dict[str, Any]:
        return {}


def _unchecked(store: KnowledgeStore, groups: StoredGroups | None) -> CheckedView:
    """The dumps as they are: a score is about the search, not about the state of the originals."""
    none = Found(_NothingFound(), "")
    return CheckedView(
        full=store, current=store, stale=none, superseded=Made(lambda _: None), newer=none, downgraded=none, refuted=none, refuted_at=none,
        by_person=none, decisions=none, noticed=none, groups=groups)
