"""The dates that a person may write in a filter, such as `7d` or `last-month`: always the same first and last day for one `now`."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

GIVE = "a date: 2026, 2026-12, 2026-12-01, today, yesterday, 7d, 2w, 3m, 1y, this-week, last-week, this-month, last-month, this-year or last-year"
_ISO = re.compile(r"(\d{4})(?:-(\d\d)(?:-(\d\d))?)?")
_AGO = re.compile(r"(\d{1,4})([dwmy])")
_NAMED = re.compile(r"(this|last)-(week|month|year)")
_KOREAN = {"오늘": "today", "어제": "yesterday", "이번주": "this-week", "지난주": "last-week", "이번달": "this-month",
           "지난달": "last-month", "올해": "this-year", "작년": "last-year"}


def _month_after(day: date, months: int) -> date:
    """The first of the month that lies `months` after the one of `day`."""
    at = day.year * 12 + day.month - 1 + months
    return date(at // 12, at % 12 + 1, 1)


def _months_ago(day: date, months: int) -> date:
    """The same day of an earlier month, or its last day when it has no such day."""
    first = _month_after(day, -months)
    return first + timedelta(days=min(day.day, (_month_after(first, 1) - first).days) - 1)


def is_lookback(text: str) -> bool:
    """True for a relative lookback such as `7d`, `2w`, `3m` or `1y`."""
    return bool(_AGO.fullmatch(text.strip().lower()))


def days_of(text: str, today: date) -> tuple[date, date] | None:
    """The first and the last day of what is written; None when it is no date."""
    text = text.strip().lower()
    text = _KOREAN.get(text.replace(" ", ""), text)
    try:
        if text in ("today", "yesterday"):
            day = today - timedelta(days=text == "yesterday")
            return day, day
        if found := _ISO.fullmatch(text):
            year, month, given = (int(x) if x else 0 for x in found.groups())
            if given:
                return date(year, month, given), date(year, month, given)
            if month:
                return date(year, month, 1), _month_after(date(year, month, 1), 1) - timedelta(days=1)
            return date(year, 1, 1), date(year, 12, 31)
        if found := _AGO.fullmatch(text):
            many, unit = int(found[1]), found[2]
            day = today - timedelta(days=many * (7 if unit == "w" else 1)) if unit in "dw" else _months_ago(today, many * (12 if unit == "y" else 1))
            return day, day
        if found := _NAMED.fullmatch(text):
            back = found[1] == "last"
            if found[2] == "week":  # from Monday to Sunday
                first = today - timedelta(days=today.weekday() + 7 * back)
                return first, first + timedelta(days=6)
            if found[2] == "month":
                first = _month_after(today, -back)
                return first, _month_after(first, 1) - timedelta(days=1)
            return date(today.year - back, 1, 1), date(today.year - back, 12, 31)
    except (ValueError, OverflowError):  # no such day, or one outside the years that a date can hold
        pass
    return None


@dataclass(frozen=True)
class Calendar:
    """One `now` for the whole command, and how a time of day without a zone is meant."""

    now: datetime
    zone: str  # as it is shown
    local: Callable[[datetime], datetime]  # gives a time without a zone the one it is meant in

    def days(self, text: str) -> tuple[date, date] | None:
        return days_of(text, self.now.date())

    def since(self, text: str) -> datetime | None:
        """From when on; the moment itself counts."""
        if exact := _moment(text):
            return exact
        found = self.days(text)
        return self._start(found[0]) if found else None

    def until(self, text: str) -> tuple[datetime, bool] | None:
        """Up to when, and whether that moment still counts: it does for a time, the start of the next day does not."""
        if exact := _moment(text):
            return exact, True
        found = self.days(text)
        return (self._start(found[1] + timedelta(days=1)), False) if found and found[1] < date.max else None

    def _start(self, day: date) -> datetime:
        return self.local(datetime(day.year, day.month, day.day))


def _moment(text: str) -> datetime | None:
    """A full time that names its zone."""
    if "T" not in text.upper():
        return None
    try:
        found = datetime.fromisoformat(text.strip())
    except ValueError:
        return None
    return found if found.tzinfo else None
