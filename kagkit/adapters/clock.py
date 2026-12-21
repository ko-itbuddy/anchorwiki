"""Clock adapters (system UTC and fixed test clock)."""

from __future__ import annotations

from datetime import datetime, timezone


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(timezone.utc)


class FixedClock:
    def __init__(self, dt: datetime) -> None:
        self._dt = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)

    def now(self) -> datetime:
        return self._dt

    def set(self, dt: datetime) -> None:
        self._dt = dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
