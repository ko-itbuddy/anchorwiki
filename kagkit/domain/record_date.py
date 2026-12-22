"""When a row was written down: since which commit of the KB it says, without a break, what it says now."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from kagkit.domain.source_date import EXACT, IN_FUTURE, KOREAN_REASONS, NOT_COMMITTED, OR_EARLIER, UNKNOWN, day_of, in_future


@dataclass(frozen=True)
class RecordDate:
    """`recorded`: the row and its evidence say since then what they say now. `first`: the row exists since then."""

    recorded_at: str = ""
    recorded_precision: str = UNKNOWN
    first_recorded_at: str = ""
    first_recorded_precision: str = UNKNOWN
    recorded_unknown_reason: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "recorded_at": self.recorded_at,
            "recorded_precision": self.recorded_precision,
            "first_recorded_at": self.first_recorded_at,
            "first_recorded_precision": self.first_recorded_precision,
            "recorded_unknown_reason": self.recorded_unknown_reason,
        }

    @staticmethod
    def from_dict(found: Mapping[str, str]) -> RecordDate:
        return RecordDate(**{name: str(found.get(name) or default) for name, default in RecordDate().to_dict().items()})


@dataclass(frozen=True)
class Seen:
    at: str
    or_earlier: bool

    @property
    def precision(self) -> str:
        return OR_EARLIER if self.or_earlier else EXACT


def record_date(since: Seen | None, first: Seen | None, reason: str, now: datetime) -> RecordDate:
    """`reason`: why `since` is missing. A date in the future is no fact."""
    if since and in_future(since.at, now):
        since, reason = None, IN_FUTURE
    if first and in_future(first.at, now):
        first = None
    return RecordDate(
        since.at if since else "", since.precision if since else UNKNOWN,
        first.at if first else "", first.precision if first else UNKNOWN,
        "" if since else reason,
    )


def describe_record(when: RecordDate) -> str:
    """"in this KB: committed 2026-12-01, first committed 2025-03-02"."""
    reason = when.recorded_unknown_reason
    if when.recorded_at:
        text = f"committed {day_of(when.recorded_at)}{' or earlier' if when.recorded_precision == OR_EARLIER else ''}"
    elif reason == NOT_COMMITTED:
        text = reason
    else:
        text = f"date unknown{f' ({reason})' if reason else ''}"
    if when.first_recorded_at and day_of(when.first_recorded_at) != day_of(when.recorded_at):
        text += f", first committed {day_of(when.first_recorded_at)}{' or earlier' if when.first_recorded_precision == OR_EARLIER else ''}"
    return f"in this KB: {text}"


def describe_record_korean(when: RecordDate) -> str:
    if when.recorded_at:
        text = f"{day_of(when.recorded_at)}{' 또는 그 이전' if when.recorded_precision == OR_EARLIER else ''} 커밋"
    else:
        reason = KOREAN_REASONS.get(when.recorded_unknown_reason, when.recorded_unknown_reason)
        text = f"날짜 알 수 없음{f' ({reason})' if reason else ''}"
    if when.first_recorded_at and day_of(when.first_recorded_at) != day_of(when.recorded_at):
        text += f", 처음은 {day_of(when.first_recorded_at)}{' 또는 그 이전' if when.first_recorded_precision == OR_EARLIER else ''}"
    return f"위키에 {text}"
