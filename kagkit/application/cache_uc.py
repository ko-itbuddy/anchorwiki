"""Application service for source cache stats, prune, and purge."""

from __future__ import annotations

import json
from typing import Any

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
    for raw in rows.table("source"):
        loc = str(raw["location"])
        resolved = loc if loc.startswith(("http://", "https://")) else fs.resolve_path(kb_dir, loc)
        src_map[str(raw["name"])] = Source(
            name=str(raw["name"]),
            kind=str(raw["kind"]),
            location=resolved,
            main_branch=str(raw["main_branch"]) if raw["main_branch"] is not None else None,
            settings_json=str(raw["settings_json"]),
        )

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
