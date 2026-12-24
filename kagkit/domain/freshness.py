"""Fetch-freshness rule (30 minutes, no bypass, empty source list fails)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

FETCH_FRESHNESS_MAX_SECONDS = 1800
STALE_FETCH_EXIT_CODE = 4
RUN_FETCH = "run fetch.py first"  # ends each message that a fetch helps against; a command puts the whole line to copy in its place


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


def _never_read(sources: list[str]) -> str:
    return f"fetch stamp missing for source {', '.join(map(repr, sources))}; {RUN_FETCH}"


def sync_mode_of(asked: str | None, configured: str, snapshotted: bool) -> str:
    """The mode of a `--sync` option, or of the settings without one. A KB read from a remote is always fetched again."""
    if snapshotted:
        return "always"
    return "auto_before_io" if asked == "auto" else asked or configured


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
            message=_never_read(sources),
        )
    if never := [src for src in sources if not stamp.get(src)]:
        return FreshnessResult(ok=False, exit_code=STALE_FETCH_EXIT_CODE, message=_never_read(never))
    cur = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    for src in sources:
        dt = _parse_iso(stamp[src])
        if dt is None:
            return FreshnessResult(
                ok=False,
                exit_code=STALE_FETCH_EXIT_CODE,
                message=f"invalid fetch timestamp for source {src!r}; {RUN_FETCH}",
            )
        age = (cur - dt).total_seconds()
        if age > max_age_seconds:
            return FreshnessResult(
                ok=False,
                exit_code=STALE_FETCH_EXIT_CODE,
                message=(
                    f"fetch stamp for source {src!r} is stale ({int(age)}s > {max_age_seconds}s); "
                    f"{RUN_FETCH}"
                ),
            )
    return FreshnessResult(ok=True, exit_code=0, message="ok")
