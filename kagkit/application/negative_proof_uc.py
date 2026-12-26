"""Canary-verified exhaustive search, negative-answer proofs, and pre-cleanup checks."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from kagkit.domain.model import Rows


@dataclass(frozen=True)
class ExhaustiveResult:
    """Outcome of searching every registered source for a term with a canary check."""

    term: str
    canary: str
    canary_ok: bool
    sources_searched: dict[str, str]
    found: tuple[str, ...]
    known: tuple[str, ...]
    unknown: tuple[str, ...]
    verdict: str  # "broken_search" | "found" | "none_found"


def _known_places(rows: Rows) -> set[str]:
    places: set[str] = set()
    for ev in rows.table("evidence"):
        source = str(ev.get("source") or "")
        loc = str(ev.get("locator_json") or "")
        if source and loc:
            import json

            try:
                data = json.loads(loc)
            except ValueError:
                continue
            path = str(data.get("path") or "")
            line = data.get("line")
            line_end = data.get("line_end", line)
            if path and isinstance(line, int):
                end = line_end if isinstance(line_end, int) and line_end >= line else line
                for num in range(line, end + 1):
                    places.add(f"{source}:{path}:{num}")
    return places


def _find_lines(
    files_by_source: Mapping[str, tuple[str, Mapping[str, str]]],
    needle: str,
) -> list[str]:
    hits: list[str] = []
    if not needle:
        return hits
    for source in sorted(files_by_source):
        _, files = files_by_source[source]
        for path in sorted(files):
            for num, line in enumerate(files[path].splitlines(), 1):
                if needle in line:
                    hits.append(f"{source}:{path}:{num}")
    return hits


def search_every_source(
    rows: Rows,
    files_by_source: Mapping[str, tuple[str, Mapping[str, str]]],
    term: str,
    *,
    canary: str,
) -> ExhaustiveResult:
    """Search every source for `term`, refusing negative verdicts when `canary` is missed."""
    commits = {source: commit for source, (commit, _) in sorted(files_by_source.items())}
    canary_hits = _find_lines(files_by_source, canary)
    if not canary or not canary_hits:
        return ExhaustiveResult(
            term=term,
            canary=canary,
            canary_ok=False,
            sources_searched=commits,
            found=(),
            known=(),
            unknown=(),
            verdict="broken_search",
        )
    hits = _find_lines(files_by_source, term)
    known_places = _known_places(rows)
    known = tuple(h for h in hits if h in known_places)
    unknown = tuple(h for h in hits if h not in known_places)
    verdict = "found" if hits else "none_found"
    return ExhaustiveResult(
        term=term,
        canary=canary,
        canary_ok=True,
        sources_searched=commits,
        found=tuple(hits),
        known=known,
        unknown=unknown,
        verdict=verdict,
    )


def build_negative_proof(result: ExhaustiveResult) -> dict[str, Any]:
    """Build a verifiable record proving nothing matched `result.term`."""
    if not result.canary_ok:
        raise ValueError("cannot record a negative proof when the canary search failed")
    if result.found:
        raise ValueError("cannot record a negative proof when matches were found")
    return {
        "term": result.term,
        "canary": result.canary,
        "sources": dict(sorted(result.sources_searched.items())),
        "verdict": "none_found",
    }


def is_negative_proof_stale(proof: Mapping[str, Any], current_commits: Mapping[str, str]) -> bool:
    """True when any source searched for `proof` changed commit or disappeared."""
    recorded = proof.get("sources")
    if not isinstance(recorded, Mapping) or not recorded:
        return True
    return any(current_commits.get(str(src)) != str(sha) for src, sha in recorded.items())


def verify_cleanup_canary(
    present_samples: Sequence[str],
    finder: Callable[[str], bool],
) -> tuple[bool, list[str]]:
    """Verify definitely-present items are found before cleaning up vanished originals."""
    if not present_samples:
        return False, []
    missed = [item for item in present_samples if not finder(item)]
    return not missed, missed
