"""When the originals of the citations in an answer last changed. Nothing about it is stored."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Any

from kagkit.domain.model import Anchor, Locator, Source
from kagkit.domain.pack_schema import Pack
from kagkit.domain.source_date import SourceDate, unknown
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
) -> dict[Cited, SourceDate]:
    """Ask each adapter once per source, for all of its citations together."""
    groups: dict[tuple[str, str], dict[Cited, tuple[Locator, Anchor]]] = {}
    for item in cited:
        spec = pack.evidence_kinds.get(str(item["kind"]))
        name = spec.adapter if spec else str(item["kind"])
        place = Locator(name, json.loads(str(item["locator_json"]))), Anchor(name, json.loads(str(item["anchor_json"])))
        groups.setdefault((str(item["source"]), name), {})[str(item["row_key"]), int(item["seq"])] = place
    found: dict[Cited, SourceDate] = {}
    for (source, name), places in groups.items():
        ask = getattr(adapters.get(name), "source_dates", None)
        try:
            dates = ask(sources[source], list(places.values())) if ask and source in sources else []
        except Exception:  # noqa: BLE001  # a date is an extra: failing to get it must not fail the answer
            dates = []
        found |= dict(zip(places, dates if len(dates) == len(places) else [unknown()] * len(places), strict=True))
    return found
