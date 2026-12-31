"""Promotion checks for evidence that the wiki cannot recheck."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from gungye_wiki.domain.pack_schema import Pack


def media_only_problem(evidence: Sequence[Mapping[str, Any]], pack: Pack | None = None) -> str:
    kinds = (str(item.get("kind") or "") for item in evidence)
    if evidence and all((pack.adapter_of(kind) if pack is not None else kind) == "media" for kind in kinds):
        return "미디어 근거만으로는 확정할 수 없습니다. 바뀌었는지 확인할 수 있는 근거를 추가하세요."
    return ""
