"""When the original behind a fact last changed, and how an answer says it. Never a guess."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone

EXACT, OR_EARLIER, UNKNOWN = "exact", "or_earlier", "unknown"
# What the date is the date of.
CHANGED, IN_FORCE, TICKET = "changed", "in force from", "ticket updated"
# Why there is no date.
NO_GIT = "not in git"
COMMIT_GONE = "commit no longer exists"
NOT_COMMITTED = "not committed yet"
NOT_STORED = "the service's date is not stored"
UNREADABLE = "git could not tell"

_KOREAN = {
    NO_GIT: "git 에 없음",
    COMMIT_GONE: "커밋이 더는 없음",
    NOT_COMMITTED: "아직 커밋 안 됨",
    NOT_STORED: "서비스의 날짜가 저장되지 않음",
    UNREADABLE: "git 이 답하지 못함",
}


@dataclass(frozen=True)
class SourceDate:
    at: str = ""  # ISO 8601, "" when unknown
    precision: str = UNKNOWN
    reason: str = ""
    meaning: str = CHANGED

    def to_dict(self) -> dict[str, str]:
        return {
            "source_changed_at": self.at,
            "date_precision": self.precision,
            "date_unknown_reason": self.reason,
            "date_meaning": self.meaning,
        }


def unknown(reason: str = "") -> SourceDate:
    return SourceDate(reason=reason)


def _moment(at: str) -> datetime | None:
    try:
        found = datetime.fromisoformat(at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return found if found.tzinfo else found.replace(tzinfo=timezone.utc)


def day_of(at: str) -> str:
    """The calendar day as the author's clock showed it, "" when `at` is no date."""
    found = _moment(at)
    return found.date().isoformat() if found else ""


def _elapsed(at: str, now: datetime) -> tuple[int, int, int] | None:
    """Full years, months and (below one month) days; None for a date in the future."""
    then = _moment(at)
    if then is None or then > now:
        return None
    start: date = then.date()
    end = now.astimezone(then.tzinfo).date()
    months = (end.year - start.year) * 12 + end.month - start.month - (end.day < start.day)
    return months // 12, months % 12, (end - start).days if months == 0 else 0


def _age(at: str, now: datetime, units: tuple[str, str, str], today: str) -> str:
    elapsed = _elapsed(at, now)
    if elapsed is None:
        return ""
    return " ".join(f"{n}{unit}" for n, unit in zip(elapsed, units, strict=True) if n) or today


def describe(when: SourceDate, now: datetime) -> str:
    day = day_of(when.at)
    if when.precision == UNKNOWN or not day:
        return "source date unknown" + (f" ({when.reason})" if when.reason else "")
    if when.meaning == TICKET:
        return f"ticket updated {day}, this text then or earlier"
    if when.precision == OR_EARLIER:
        return f"in this repository since {day} or earlier"
    age = _age(when.at, now, (" y", " m", " d"), "today")
    return f"{when.meaning} {day}" + (f" ({age})" if age else "")


def describe_korean(when: SourceDate, now: datetime) -> str:
    day = day_of(when.at)
    if when.precision == UNKNOWN or not day:
        reason = _KOREAN.get(when.reason, when.reason)
        return "원본 날짜 알 수 없음" + (f" ({reason})" if reason else "")
    if when.meaning == TICKET:
        return f"티켓 수정일 {day}, 이 글은 그날 또는 그 이전"
    if when.precision == OR_EARLIER:
        return f"{day} 또는 그 이전부터 이 저장소에 있음"
    age = _age(when.at, now, ("년", "개월", "일"), "")
    tail = f" ({age} 전)" if age else " (오늘)" if _elapsed(when.at, now) else ""
    return f"{day} {'시행' if when.meaning == IN_FORCE else '변경'}{tail}"
