"""When a row was written down: the first commit of the KB that has what the row says now."""

from __future__ import annotations

from dataclasses import dataclass

from kagkit.domain.source_date import EXACT, OR_EARLIER, UNKNOWN, day_of


@dataclass(frozen=True)
class RecordDate:
    """`recorded`: the row says since then what it says now. `first`: the row exists since then."""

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


@dataclass(frozen=True)
class Seen:
    at: str
    or_earlier: bool

    @property
    def precision(self) -> str:
        return OR_EARLIER if self.or_earlier else EXACT


def record_date(row: Seen | None, evidence: list[Seen | None], first: Seen | None, reason: str) -> RecordDate:
    """The youngest part decides since when the row says what it says. `reason`: why a part is missing."""
    parts = [row, *evidence]
    known = [p for p in parts if p is not None]
    recorded = max(known, key=lambda p: (day_of(p.at), p.at)) if len(known) == len(parts) else None
    return RecordDate(
        recorded.at if recorded else "", recorded.precision if recorded else UNKNOWN,
        first.at if first else "", first.precision if first else UNKNOWN,
        "" if recorded else reason,
    )


_REASONS = {"not in git": "git 에 없음", "not committed yet": "아직 커밋 안 됨", "git could not tell": "git 이 답하지 못함"}


def describe_record(when: RecordDate) -> str:
    """"written 2026-12-01, first recorded 2025-03-02"."""
    if not when.recorded_at:
        text = when.recorded_unknown_reason if when.recorded_unknown_reason == "not committed yet" else "record date unknown"
    else:
        text = f"written {day_of(when.recorded_at)}{' or earlier' if when.recorded_precision == OR_EARLIER else ''}"
    if when.first_recorded_at and day_of(when.first_recorded_at) != day_of(when.recorded_at):
        text += f", first recorded {day_of(when.first_recorded_at)}{' or earlier' if when.first_recorded_precision == OR_EARLIER else ''}"
    return text


def describe_record_korean(when: RecordDate) -> str:
    if not when.recorded_at:
        reason = _REASONS.get(when.recorded_unknown_reason, when.recorded_unknown_reason)
        text = f"기록 날짜 알 수 없음{f' ({reason})' if reason else ''}"
    else:
        text = f"{day_of(when.recorded_at)}{' 또는 그 이전' if when.recorded_precision == OR_EARLIER else ''} 기록"
    if when.first_recorded_at and day_of(when.first_recorded_at) != day_of(when.recorded_at):
        text += f", 처음 기록 {day_of(when.first_recorded_at)}{' 또는 그 이전' if when.first_recorded_precision == OR_EARLIER else ''}"
    return text
