"""`law` evidence adapter: act/article/clause/item with effective_from + version + sha256."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

from kagkit.adapters.vcs.git_facts import once
from kagkit.adapters.vcs.source_files import content_state, files_under, read_text, sha256_text
from kagkit.domain.cache_policy import check_cache_path_admission
from kagkit.domain.chunking import chunk_law_articles
from kagkit.domain.model import (
    Anchor,
    CachePolicy,
    Drift,
    DriftStatus,
    Locator,
    Source,
)
from kagkit.domain.source_date import EXACT, IN_FORCE, SourceDate, day_of, unknown

_PARSE_RE = re.compile(
    r"^(?P<act>.+?)\s+(?P<article>제\d+조(?:의\d+)?)"
    r"(?:\s+제(?P<clause>\d+)항)?"
    r"(?:\s+제?(?P<item>[^\s(]+)호)?"
    r"(?:\s*\(effective_from\s+(?P<eff>\d{4}-\d{2}-\d{2})(?:,\s*v=(?P<ver>[^)]+))?\))?"
    r"(?:@[0-9a-fA-F]+)?$"
)


def _parse_amends_target(text: str) -> str | None:
    m = re.search(r"amends\s*[:=]\s*(.+)", text)
    return m.group(1).strip() if m else None


class LawEvidenceAdapter:
    kind = "law"

    def parse(self, text: str) -> Locator:
        m = _PARSE_RE.match(text.strip())
        if not m:
            raise ValueError(f"cannot parse law locator: {text!r}")
        data: dict[str, Any] = {
            "act": m.group("act").strip(),
            "article": m.group("article").strip(),
            "clause": int(m.group("clause") or 1),
            "item": (m.group("item") or "").strip(),
        }
        if m.group("eff"):
            data["effective_from"] = m.group("eff")
        if m.group("ver"):
            data["version"] = m.group("ver").strip()
        return Locator(kind=self.kind, data=data)

    def format(self, loc: Locator, anc: Anchor) -> str:
        act = str(loc.data.get("act", ""))
        art = str(loc.data.get("article", ""))
        eff = str(anc.data.get("effective_from", loc.data.get("effective_from", "")))
        ver = str(anc.data.get("version", loc.data.get("version", "v1")))
        sha = str(anc.data.get("sha256", ""))[:7]
        meta = f" (effective_from {eff}, v={ver})" if eff else f" (v={ver})"
        suffix = f"@{sha}" if sha else ""
        return f"{act} {art}{meta}{suffix}"

    def _scan_versions(self, src: Source) -> list[dict[str, Any]]:
        """Every article across all regulation files in `src`, read once per command. A file that cannot be read may hold
        a newer version: then nobody can say which one holds, and its error goes to the caller."""
        entries, error = self._versions_and_error(src)
        if error:
            raise error
        return entries

    def _versions_and_error(self, src: Source) -> tuple[list[dict[str, Any]], Exception | None]:
        return once(("law_versions", src.name, src.location), lambda: self._read_versions(src))

    def _read_versions(self, src: Source) -> tuple[list[dict[str, Any]], Exception | None]:
        error: Exception | None = None
        base = Path(src.location).resolve()
        entries: list[dict[str, Any]] = []
        for p in files_under(base, "*.md", "*.txt"):
            rel = p.name if base.is_file() else p.relative_to(base).as_posix()
            try:
                full = read_text(p)
            except (OSError, ValueError) as exc:
                error = error or exc
                continue
            amends = _parse_amends_target(full)
            for c in chunk_law_articles(src.name, rel, full):
                entries.append(
                    {
                        "act": str(c.locator["act"]),
                        "amends": amends,
                        "article": str(c.locator["article"]),
                        "effective_from": str(c.locator.get("effective_from", "")),
                        "version": str(c.locator.get("version", "v1")),
                        "file": rel,
                        "locator": dict(c.locator),
                        "text": c.text,
                        "full_text": full,
                        "sha256": sha256_text(c.text),
                    }
                )
        return entries, error

    def _family_entries(self, entries: list[dict[str, Any]], act: str, article: str) -> list[dict[str, Any]]:
        """Return all versions of `article` in the same act or amending that act."""
        family = [
            e
            for e in entries
            if e["article"] == article and (e["act"] == act or e["amends"] == act)
        ]
        # If the locator pointed at the amending act itself, also include the base act.
        amends_targets = {e["amends"] for e in family if e["amends"]}
        if amends_targets:
            for e in entries:
                if e["article"] == article and e["act"] in amends_targets and e not in family:
                    family.append(e)
        family.sort(key=lambda e: (e["effective_from"], e["version"], e["file"]))
        return family

    def read_full(self, src: Source, loc: Locator, anc: Anchor) -> tuple[str, str]:
        act = str(loc.data.get("act", ""))
        art = str(loc.data.get("article", ""))
        eff = str(anc.data.get("effective_from", loc.data.get("effective_from", "")))
        ver = str(anc.data.get("version", loc.data.get("version", "")))
        entries = self._scan_versions(src)
        for e in entries:
            if e["act"] == act and e["article"] == art:
                if eff and e["effective_from"] != eff:
                    continue
                if ver and e["version"] != ver:
                    continue
                return e["full_text"], e["text"]
        family = self._family_entries(entries, act, art)
        for e in family:
            if eff and e["effective_from"] == eff:
                return e["full_text"], e["text"]
        if family:
            return family[-1]["full_text"], family[-1]["text"]
        raise FileNotFoundError(f"article not found: {act} {art} ({eff})")

    def read(self, src: Source, loc: Locator, anc: Anchor) -> str:
        _, snippet = self.read_full(src, loc, anc)
        return snippet

    def anchor(self, src: Source, loc: Locator) -> Anchor:
        act = str(loc.data.get("act", ""))
        art = str(loc.data.get("article", ""))
        eff = str(loc.data.get("effective_from", ""))
        ver = str(loc.data.get("version", ""))
        entries, _ = self._versions_and_error(src)  # this very article is wanted, whatever another file holds
        for e in entries:
            if e["act"] == act and e["article"] == art:
                if eff and e["effective_from"] != eff:
                    continue
                if ver and e["version"] != ver:
                    continue
                return Anchor(
                    kind=self.kind,
                    data={
                        "effective_from": e["effective_from"],
                        "version": e["version"],
                        "sha256": e["sha256"],
                    },
                )
        raise FileNotFoundError(f"cannot anchor missing article: {act} {art}")

    def is_current(self, src: Source, loc: Locator, anc: Anchor) -> Drift:
        act = str(loc.data.get("act", ""))
        art = str(loc.data.get("article", ""))
        eff = str(anc.data.get("effective_from", ""))
        ver = str(anc.data.get("version", ""))
        expected_sha = str(anc.data.get("sha256", ""))
        entries = self._scan_versions(src)
        family = self._family_entries(entries, act, art)
        if not family:
            return Drift(status=DriftStatus.GONE, detail=f"{act} {art} gone from all versions")

        exact = next(
            (
                e
                for e in family
                if (not eff or e["effective_from"] == eff)
                and (not ver or e["version"] == ver)
            ),
            None,
        )
        latest = family[-1]
        if exact is not None:
            if exact["sha256"] != expected_sha:
                return Drift(
                    status=DriftStatus.CHANGED,
                    detail=f"text differs for {act} {art} ({eff})",
                )
            if (
                latest["effective_from"] > exact["effective_from"]
                or (
                    latest["effective_from"] == exact["effective_from"]
                    and latest["version"] != exact["version"]
                )
            ):
                new_anc = Anchor(
                    kind=self.kind,
                    data={
                        "effective_from": latest["effective_from"],
                        "version": latest["version"],
                        "sha256": latest["sha256"],
                    },
                )
                return Drift(
                    status=DriftStatus.SUPERSEDED,
                    detail=f"superseded by {latest['act']} {art} (effective_from {latest['effective_from']})",
                    new_locator=Locator(kind=self.kind, data=dict(latest["locator"])),
                    new_anchor=new_anc,
                )
            return Drift(status=DriftStatus.SAME, detail="in force")

        # Anchored version missing; check if exact text moved to another file/article.
        moved = next((e for e in entries if e["sha256"] == expected_sha), None)
        if moved is not None:
            return Drift(
                status=DriftStatus.MOVED,
                detail=f"moved to {moved['file']} {moved['article']}",
                new_locator=Locator(kind=self.kind, data=dict(moved["locator"])),
                new_anchor=Anchor(
                    kind=self.kind,
                    data={
                        "effective_from": moved["effective_from"],
                        "version": moved["version"],
                        "sha256": moved["sha256"],
                    },
                ),
            )
        return Drift(status=DriftStatus.GONE, detail=f"{act} {art} ({eff}) missing")

    def source_dates(self, src: Source, cited: list[tuple[Locator, Anchor]]) -> list[SourceDate]:
        """A law has the day it came into force, which is not the day its text was changed."""
        days = [day_of(str(anc.data.get("effective_from") or "")) for _, anc in cited]
        return [SourceDate(day, EXACT, meaning=IN_FORCE) if day else unknown() for day in days]

    def is_servable(
        self, src: Source, anc: Anchor, as_of: date | None = None
    ) -> bool:
        expected_sha = str(anc.data.get("sha256", ""))
        eff = str(anc.data.get("effective_from", ""))
        ver = str(anc.data.get("version", ""))
        entries = self._scan_versions(src)
        matched = next(
            (
                e
                for e in entries
                if e["sha256"] == expected_sha
                and (not eff or e["effective_from"] == eff)
                and (not ver or e["version"] == ver)
            ),
            None,
        )
        if matched is None:
            return False
        if as_of is None:
            # Historical versions remain servable when no as_of cutoff is asked.
            return True
        cutoff = as_of.isoformat()
        family = self._family_entries(entries, matched["act"], matched["article"])
        in_force = [e for e in family if e["effective_from"] <= cutoff]
        if not in_force:
            return False
        latest = in_force[-1]
        return (
            latest["effective_from"] == matched["effective_from"]
            and latest["version"] == matched["version"]
        )

    def cache_policy(self, src: Source, loc: Locator) -> CachePolicy:
        file_ref = str(loc.data.get("file", f"{loc.data.get('act', 'law')}.md"))
        ok, reason = check_cache_path_admission(file_ref)
        if not ok:
            return CachePolicy(allowed=False, reason=reason)
        return CachePolicy(allowed=True, key=f"{src.name}:law:{file_ref}", reason="ok")

    def state(self, src: Source) -> str | None:
        return content_state(Path(src.location).resolve())
