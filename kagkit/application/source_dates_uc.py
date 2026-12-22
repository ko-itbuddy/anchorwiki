"""When the originals of the citations in an answer last changed. Nothing about it is stored."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any

from kagkit.domain.model import Anchor, DriftStatus, Locator, Source
from kagkit.domain.pack_schema import Pack
from kagkit.domain.source_date import CHANGED_SINCE, IN_FORCE, IN_FUTURE, NOT_CHECKED, NOT_ON_BRANCH, SHALLOW, SourceDate, in_future, unknown
from kagkit.ports.protocols import EvidenceAdapter

Cited = tuple[str, int]
"""An evidence row as (row key, seq), or a chunk as (chunk id, 0)."""


def chunk_as_cited(chunk: Mapping[str, Any], sources: Mapping[str, Source]) -> dict[str, Any]:
    """A chunk cites its source the way an evidence row does."""
    source = sources.get(str(chunk["source"]))
    return {
        "row_key": chunk["chunk_id"], "seq": 0, "kind": source.kind if source else "",
        **{key: chunk[key] for key in ("source", "locator_json", "anchor_json")},
    }


def date_citations(
    cited: Iterable[Mapping[str, Any]],
    pack: Pack,
    sources: Mapping[str, Source],
    adapters: Mapping[str, EvidenceAdapter],
    now: datetime,
    drift: Mapping[Cited, str],
) -> dict[Cited, SourceDate]:
    """Ask each adapter once per source, for all of its citations together.

    `drift` names what is wrong with a citation: a text that no longer holds gets no date.
    """
    groups: dict[tuple[str, str], dict[Cited, tuple[Locator, Anchor]]] = {}
    found: dict[Cited, SourceDate] = {}
    for item in cited:
        place_of = str(item["row_key"]), int(item["seq"])
        if drift.get(place_of) == DriftStatus.UNCHECKED.value:
            found[place_of] = unknown(NOT_CHECKED)
            continue
        spec = pack.evidence_kinds.get(str(item["kind"]))
        name = spec.adapter if spec else str(item["kind"])
        place = Locator(name, json.loads(str(item["locator_json"]))), Anchor(name, json.loads(str(item["anchor_json"])))
        groups.setdefault((str(item["source"]), name), {})[place_of] = place
    for (source, name), places in groups.items():
        ask = getattr(adapters.get(name), "source_dates", None)
        try:
            dates = ask(sources[source], list(places.values())) if ask and source in sources else []
        except Exception:  # noqa: BLE001  # a date is an extra: failing to get it must not fail the answer
            dates = []
        found |= dict(zip(places, dates if len(dates) == len(places) else [unknown()] * len(places), strict=True))

    def held(place: Cited, when: SourceDate) -> SourceDate:
        if place in drift and when.reason not in (NOT_CHECKED, NOT_ON_BRANCH, SHALLOW):
            return unknown(CHANGED_SINCE)
        return unknown(IN_FUTURE) if when.meaning != IN_FORCE and in_future(when.at, now) else when

    return {place: held(place, when) for place, when in found.items()}
