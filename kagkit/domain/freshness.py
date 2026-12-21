"""Fetch-freshness rule (30 minutes, no bypass, empty source list fails)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

FETCH_FRESHNESS_MAX_SECONDS = 1800
STALE_FETCH_EXIT_CODE = 4


@dataclass(frozen=True)
class FreshnessResult:
    ok: bool
    exit_code: int
    message: str


def _parse_iso(ts: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def require_fresh_fetch(
    sources: list[str],
    stamp: dict[str, str] | None,
    now: datetime,
    max_age_seconds: int = FETCH_FRESHNESS_MAX_SECONDS,
) -> FreshnessResult:
    """Enforce fetch freshness. Empty source list is an error, not a pass."""
    if not sources:
        return FreshnessResult(
            ok=False,
            exit_code=STALE_FETCH_EXIT_CODE,
            message="fetch freshness check failed: empty source list",
        )
    if not stamp:
        return FreshnessResult(
            ok=False,
            exit_code=STALE_FETCH_EXIT_CODE,
            message="fetch stamp missing; run fetch.py first",
        )
    cur = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    for src in sources:
        ts = stamp.get(src)
        if not ts:
            return FreshnessResult(
                ok=False,
                exit_code=STALE_FETCH_EXIT_CODE,
                message=f"fetch stamp missing for source {src!r}; run fetch.py first",
            )
        dt = _parse_iso(ts)
        if dt is None:
            return FreshnessResult(
                ok=False,
                exit_code=STALE_FETCH_EXIT_CODE,
                message=f"invalid fetch timestamp for source {src!r}; run fetch.py first",
            )
        age = (cur - dt).total_seconds()
        if age > max_age_seconds:
            return FreshnessResult(
                ok=False,
                exit_code=STALE_FETCH_EXIT_CODE,
                message=(
                    f"fetch stamp for source {src!r} is stale ({int(age)}s > {max_age_seconds}s); "
                    "run fetch.py first"
                ),
            )
    return FreshnessResult(ok=True, exit_code=0, message="ok")
