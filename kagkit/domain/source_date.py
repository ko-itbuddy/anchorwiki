"""When the original behind a fact last changed, and how an answer says it. Never a guess."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timezone

EXACT, OR_EARLIER, UNKNOWN = "exact", "or_earlier", "unknown"
# What the date is the date of.
CHANGED, IN_FORCE, TICKET = "lines_changed", "in_force_from", "ticket_updated"
# Why there is no date.
NO_GIT = "not in git"
COMMIT_GONE = "commit left the history"
SHALLOW = "shallow clone"
NOT_COMMITTED = "not committed yet"
NOT_STORED = "the service's date is not stored"
UNREADABLE = "git could not tell"
IGNORE_LIST = "git's setting blame.ignoreRevsFile names a missing file"
NO_PAGE_DATE = "a saved page does not say when it changed"
NO_PAPER_DATE = "a paper is cited by version, without a date"

_KOREAN = {
    NO_GIT: "git 에 없음",
    COMMIT_GONE: "커밋이 이력에서 빠짐",
    SHALLOW: "얕은 복제",
    NOT_COMMITTED: "아직 커밋 안 됨",
    NOT_STORED: "서비스의 날짜가 저장되지 않음",
    UNREADABLE: "git 이 답하지 못함",
    IGNORE_LIST: "git 설정 blame.ignoreRevsFile 의 파일이 없음",
    NO_PAGE_DATE: "저장한 웹 페이지에는 바뀐 날짜가 없음",
    NO_PAPER_DATE: "논문은 날짜 없이 버전으로 인용함",
}


@dataclass(frozen=True)
class SourceDate:
    at: str = ""  # ISO 8601, "" when unknown
    precision: str = UNKNOWN
    reason: str = ""
    meaning: str = CHANGED

    def to_dict(self) -> dict[str, str]:
        return {
            "source_date": self.at,
            "date_precision": self.precision,
            "date_unknown_reason": self.reason,
            "date_meaning": self.meaning,
        }


def unknown(reason: str = "") -> SourceDate:
    return SourceDate(reason=reason)


def since_missing(versions: Iterable[tuple[str, str | None]], has_it: Callable[[str], bool]) -> str:
    """`versions` newest first: the date since when none has the text; "" when that cannot be told."""
    since = ""
    for at, text in versions:
        if text is not None and has_it(text):
            return since
        since = at
    return ""  # no version had it: the text came from somewhere else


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
    words = "in force from" if when.meaning == IN_FORCE else "lines changed"
    return f"{words} {day}" + (f" ({age})" if age else "")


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
