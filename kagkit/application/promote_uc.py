"""Promotion checks for evidence that the wiki cannot recheck."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def media_only_problem(evidence: Sequence[Mapping[str, Any]]) -> str:
    if evidence and all(item.get("kind") == "media" for item in evidence):
        return "미디어 근거만으로는 확정할 수 없습니다. 바뀌었는지 확인할 수 있는 근거를 추가하세요."
    return ""
