"""Application service for source cache stats, prune, and purge."""

from __future__ import annotations

import json
from typing import Any

from kagkit.application.sources import own_sources, resolve_source
from kagkit.domain.model import Anchor, Source
from kagkit.ports.protocols import DumpCodec, EvidenceAdapter, SourceCache, WorkspaceFS


def prune_cache_for_kb(
    cache: SourceCache,
    fs: WorkspaceFS,
    codec: DumpCodec,
    evidence_adapters: dict[str, EvidenceAdapter],
    *,
    kb_dir: str,
    dump_dir: str,
) -> int:
    rows = codec.read(dump_dir)
    src_map: dict[str, Source] = {}
    for raw in own_sources(rows.table("source")):
        src_map[str(raw["name"])] = resolve_source(raw, kb_dir, fs)

    def _is_servable(src_name: str, kind: str, anchor_json: str) -> bool:
        src = src_map.get(src_name)
        ad = evidence_adapters.get(kind)
        if src is None or ad is None:
            return False
        try:
            anc = Anchor(kind=kind, data=json.loads(anchor_json))
        except ValueError:
            return False
        return ad.is_servable(src, anc, as_of=None)

    return cache.prune(_is_servable)


def cache_stats(cache: SourceCache) -> dict[str, Any]:
    return cache.stats()


def purge_cache(cache: SourceCache) -> int:
    return cache.purge()
