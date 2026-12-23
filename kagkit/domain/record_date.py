"""When a row was written down and last changed, as an answer says it."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from kagkit.domain.model import Rows
from kagkit.domain.row_time import COMMIT_DATE, Lines, precision, times_of
from kagkit.domain.source_date import IN_FUTURE, KOREAN_REASONS, UNKNOWN, day_of, in_future

NO_TIMES = "this knowledge base stores no dates yet"  # `migrate.py --times`
NOT_STORED = "none was stored"
ELSEWHERE = "changed by something else than this program"
_KOREAN = KOREAN_REASONS | {
    NO_TIMES: "이 위키는 아직 날짜를 저장하지 않음", NOT_STORED: "저장된 날짜 없음", ELSEWHERE: "이 프로그램 밖에서 바뀜",
}
_SKEW = timedelta(minutes=5)  # between the clocks of two computers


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
    """A commit that a history shows."""

    at: str
    or_earlier: bool


def record_dates(keys: Iterable[str], rows: Rows, times: Lines, now: datetime) -> dict[str, RecordDate]:
    """Row key -> its dates. `rows` holds the rows of the keys, and their evidence, as they are stored."""
    asked = list(dict.fromkeys(keys))
    lines = times_of(rows, times, frozenset(asked))
    return {key: _date(lines.get(key), times, now) for key in asked}


def _date(line: Mapping[str, Any] | None, times: Lines, now: datetime) -> RecordDate:
    if line is None:
        return RecordDate(recorded_unknown_reason=NOT_STORED)
    created, updated = line["created_at"], line["updated_at"]
    reason = "" if updated else ELSEWHERE if any(x["updated_at"] for x in times[line["row_key"]]) else NOT_STORED
    if updated and in_future(updated, now + _SKEW):
        updated, reason = None, IN_FUTURE
    if created and in_future(created, now + _SKEW):
        created = None
    return RecordDate(updated or "", precision(updated, times), created or "", precision(created, times), reason)


def node_times(rows: Rows, times: Lines, now: datetime) -> dict[str, dict[str, str]]:
    """The field of a filter -> node -> its time, as `record_dates` gives it. Without a time a node is left out."""
    if not times:
        return {}
    known = {key: _date(line, times, now) for key, line in times_of(rows, times, frozenset(k for k in times if k.startswith("node:"))).items()}
    return {
        "@created": {key.removeprefix("node:"): d.first_recorded_at for key, d in known.items() if d.first_recorded_at},
        "@updated": {key.removeprefix("node:"): d.recorded_at for key, d in known.items() if d.recorded_at},
    }


def _day(at: str) -> str:
    """In the zone of this computer: what was written this morning is of today."""
    return datetime.fromisoformat(at).astimezone().date().isoformat() if day_of(at) else ""


def describe_record(when: RecordDate) -> str:
    """"in this KB: since 2026-12-01, first written 2025-03-02"."""
    if when.recorded_at:
        text = f"since {_day(when.recorded_at)}{' (commit date)' if when.recorded_precision == COMMIT_DATE else ''}"
    else:
        text = f"date unknown{f' ({when.recorded_unknown_reason})' if when.recorded_unknown_reason else ''}"
    if when.first_recorded_at and _day(when.first_recorded_at) != _day(when.recorded_at):
        text += f", first written {_day(when.first_recorded_at)}{' (commit date)' if when.first_recorded_precision == COMMIT_DATE else ''}"
    return f"in this KB: {text}"


def describe_record_korean(when: RecordDate) -> str:
    if when.recorded_at:
        text = f"{_day(when.recorded_at)}{' 커밋' if when.recorded_precision == COMMIT_DATE else ' 기록'}"
    else:
        reason = _KOREAN.get(when.recorded_unknown_reason, when.recorded_unknown_reason)
        text = f"날짜 알 수 없음{f' ({reason})' if reason else ''}"
    if when.first_recorded_at and _day(when.first_recorded_at) != _day(when.recorded_at):
        text += f", 처음은 {_day(when.first_recorded_at)}{' 커밋' if when.first_recorded_precision == COMMIT_DATE else ''}"
    return f"위키에 {text}"
