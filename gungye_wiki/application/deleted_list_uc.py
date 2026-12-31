"""What was deleted between two days: a list of its own, never beside live rows."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from gungye_wiki.application.removal_uc import Gone
from gungye_wiki.domain.asked_dates import Calendar
from gungye_wiki.domain.filters import FilterError, as_of, bound
from gungye_wiki.domain.redaction import mask_values

PAGE = 20


@dataclass(frozen=True)
class DeletedList:
    asked: tuple[str, ...]  # each date as it was read and as it was asked
    items: tuple[dict[str, Any], ...]
    total: int
    undated: int  # left out by a date, since theirs is not known
    next: str  # row key for --after, "" = no further page

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "asked": list(self.asked), "items": list(self.items)}


def _shown(one: Gone) -> dict[str, Any]:
    return {
        "row_key": mask_values(one.key), "label": mask_values(one.label), "deleted_at": one.at or None,
        "reason": mask_values(one.reason), "with_it": one.hung, "state": one.state}


def page_of_deleted(
    gone: Sequence[Gone], calendar: Calendar, given: Mapping[str, str | None], limit: int | None, after: str | None, most: int,
) -> DeletedList:
    """`gone` comes with the latest first. `given`: `since` and `until` -> what was written."""
    if limit is not None and not 1 <= limit <= most:
        raise FilterError(f"--limit goes from 1 to {most}, the row budget of the pack; use --after <next> for the next page")
    asked, bounds = [], []
    for way, text in given.items():
        if text is not None:
            op, stored, shown = bound(calendar, f"--deleted-{way}", text)
            bounds.append((op, stored))
            asked.append(f"deleted {op} {shown}" + (f" (asked {text})" if text != shown else ""))
    if any("(asked " in line for line in asked):
        asked.append(as_of(calendar))
    undated = sum(not one.at for one in gone) if bounds else 0
    rows = list(gone)
    for op, stored in bounds:
        rows = [r for r in rows if r.at and (r.at >= stored if op == ">=" else r.at <= stored if op == "<=" else r.at < stored)]
    items = [_shown(one) for one in rows]
    names = [item["row_key"] for item in items]
    if after and after not in names:
        raise FilterError(f"--after {after!r}: this list does not hold that row key; start again without --after")
    start = names.index(after) + 1 if after else 0
    stop = start + (limit or PAGE)
    return DeletedList(tuple(asked), tuple(items[start:stop]), len(items), undated, names[stop - 1] if stop < len(names) else "")
