"""Application service for source cache stats, prune, and purge."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.model import Anchor, Source
from gungye_wiki.ports.protocols import DumpCodec, EvidenceAdapter, SourceCache, WorkspaceFS


def prune_unservable(cache: SourceCache, sources: Mapping[str, Source], adapters: Mapping[str, EvidenceAdapter]) -> int:
    def is_servable(name: str, kind: str, anchor_json: str) -> bool:
        source, adapter = sources.get(name), adapters.get(kind)
        if source is None or adapter is None:
            return False
        try:
            anchor = Anchor(kind=kind, data=json.loads(anchor_json))
        except ValueError:
            return False
        return adapter.is_servable(source, anchor, as_of=None)

    return cache.prune(is_servable)


def prune_cache_for_kb(
    cache: SourceCache,
    fs: WorkspaceFS,
    codec: DumpCodec,
    evidence_adapters: dict[str, EvidenceAdapter],
    *,
    kb_dir: str,
    dump_dir: str,
) -> int:
    with codec.look(dump_dir, "source") as look:
        sources = own_sources(look.find("source"))
    return prune_unservable(cache, {str(raw["name"]): resolve_source(raw, kb_dir, fs) for raw in sources}, evidence_adapters)


def cache_stats(cache: SourceCache) -> dict[str, Any]:
    return cache.stats()


def purge_cache(cache: SourceCache) -> int:
    return cache.purge()
