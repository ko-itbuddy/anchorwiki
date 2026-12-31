"""Portable context references. A handoff leaves item text in its source KB."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Any

from gungye_wiki.domain.signs import is_hex

UNVERIFIED_REVISION = "0" * 64
MAX_HANDOFF_BYTES = 1_048_576
MAX_HANDOFF_REFS = 512


@dataclass(frozen=True)
class Reference:
    kb: str
    item: str
    content: str
    revision: str


@dataclass(frozen=True)
class Handoff:
    task: str
    items: tuple[Reference, ...]
    omitted: int = 0

    def text(self) -> str:
        return json.dumps({"format": 1, **asdict(self)}, ensure_ascii=False, separators=(",", ":")) + "\n"

    @classmethod
    def read(cls, text: str) -> Handoff:
        data = json.loads(text)
        if not isinstance(data, dict) or set(data) != {"format", "task", "items", "omitted"} or data["format"] != 1:
            raise ValueError("unsupported handoff manifest")
        if not isinstance(data["task"], str) or not data["task"].strip() or not isinstance(data["items"], list):
            raise ValueError("invalid handoff task or items")
        if type(data["omitted"]) is not int or data["omitted"] < 0:
            raise ValueError("invalid omitted count")
        check_reference_count(len(data["items"]))
        refs = tuple(_reference(row) for row in data["items"])
        if not refs or len({(ref.kb, ref.item) for ref in refs}) != len(refs):
            raise ValueError("handoff needs unique item references")
        return cls(data["task"], refs, data["omitted"])


def check_reference_count(count: int) -> None:
    if count > MAX_HANDOFF_REFS:
        raise ValueError(f"handoff exceeds the limit of {MAX_HANDOFF_REFS} references")


def _reference(row: Any) -> Reference:
    if (
        not isinstance(row, dict) or set(row) != {"kb", "item", "content", "revision"}
        or any(not isinstance(v, str) or not v.strip() for v in row.values())
        or not is_hex(row["content"], 64) or not is_hex(row["revision"], 64)
    ):
        raise ValueError("invalid handoff reference")
    return Reference(row["kb"], row["item"], row["content"], row["revision"])


def compact(task: str, refs: tuple[Reference, ...], max_bytes: int) -> Handoff:
    if not task.strip() or not refs:
        raise ValueError("handoff needs a task and at least one matching item")
    max_bytes = min(max_bytes, MAX_HANDOFF_BYTES)
    kept: list[Reference] = []
    for ref in refs:
        if len(kept) == MAX_HANDOFF_REFS:
            break
        trial = Handoff(task, (*kept, ref), len(refs) - len(kept) - 1)
        if len(trial.text().encode("utf-8")) <= max_bytes:
            kept.append(ref)
    if not kept:
        raise ValueError("byte budget is too small for a handoff reference")
    return Handoff(task, tuple(kept), len(refs) - len(kept))
