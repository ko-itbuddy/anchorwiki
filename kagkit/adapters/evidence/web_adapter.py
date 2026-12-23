"""`web` evidence adapter: offline committed text snapshots (never fetches during query)."""

from __future__ import annotations

import re
from datetime import date
from os.path import isfile  # those of Path stop with an error below a closed folder
from pathlib import Path
from typing import Any

from kagkit.adapters.vcs.inside import inside, is_inside
from kagkit.adapters.vcs.source_files import content_state, read_text, text_sha256
from kagkit.domain.cache_policy import check_cache_path_admission
from kagkit.domain.chunking import chunk_web_sections
from kagkit.domain.model import (
    unsafe_relpath,
    Anchor,
    CachePolicy,
    Drift,
    DriftStatus,
    Locator,
    Source,
)
from kagkit.domain.source_date import NO_PAGE_DATE, SourceDate, unknown

_PARSE_RE = re.compile(r"^(?P<url>https?://[^#]+)#(?P<fragment>.+)$")


class WebEvidenceAdapter:
    reads_folder = False  # but the pages kept in the knowledge base
    kind = "web"

    def __init__(self, snapshots_dir: str | None = None) -> None:
        self.snapshots_dir = Path(snapshots_dir) if snapshots_dir else None

    def parse(self, text: str) -> Locator:
        m = _PARSE_RE.match(text.strip())
        if not m:
            raise ValueError(f"cannot parse web locator: {text!r}")
        return Locator(
            kind=self.kind,
            data={"url": m.group("url").strip(), "fragment": m.group("fragment").strip()[:80]},
        )

    def format(self, loc: Locator, anc: Anchor) -> str:
        url = str(loc.data.get("url", ""))
        frag = str(loc.data.get("fragment", ""))[:40]
        ret = str(anc.data.get("retrieved_at", ""))
        suffix = f" ({ret})" if ret else ""
        return f"{url}#{frag}{suffix}"

    def _snapshot_path(self, src: Source, loc: Locator, anc: Anchor) -> Path:
        snap_name = str(anc.data.get("snapshot") or loc.data.get("snapshot") or src.settings.get("snapshot", ""))
        if snap_name and self.snapshots_dir is not None and not unsafe_relpath(snap_name):
            cand = self.snapshots_dir / snap_name
            if cand.is_file() and is_inside(self.snapshots_dir, cand):
                return cand
        base = Path(src.location)
        if isfile(base):
            return base
        if self.snapshots_dir is not None and self.snapshots_dir.is_dir():
            files = [
                p for pattern in ("*.txt", "*.md") for p in sorted(inside(self.snapshots_dir, self.snapshots_dir.glob(pattern)))
            ]
            if files:
                return files[0]
        raise FileNotFoundError(f"web snapshot not found for {src.name}")

    def read_full(self, src: Source, loc: Locator, anc: Anchor) -> tuple[str, str]:
        path = self._snapshot_path(src, loc, anc)
        raw = read_text(path)
        fragment = str(loc.data.get("fragment", ""))
        for c in chunk_web_sections(src.name, str(loc.data.get("url", "")), raw):
            if fragment and fragment in c.text:
                return raw, c.text
        if not fragment:
            return raw, raw
        raise FileNotFoundError(f"fragment not found in snapshot: {fragment[:40]!r}")

    def read(self, src: Source, loc: Locator, anc: Anchor) -> str:
        _, snippet = self.read_full(src, loc, anc)
        return snippet

    def anchor(self, src: Source, loc: Locator) -> Anchor:
        path = self._snapshot_path(src, loc, Anchor(kind=self.kind, data={}))
        raw = read_text(path)
        ret = str(src.settings.get("retrieved_at") or "")  # never invented: without one there is no date
        return Anchor(
            kind=self.kind,
            data={**({"retrieved_at": ret} if ret else {}), "snapshot": path.name, "sha256": text_sha256(raw)},
        )

    def is_current(self, src: Source, loc: Locator, anc: Anchor) -> Drift:
        try:
            path = self._snapshot_path(src, loc, anc)
        except FileNotFoundError:
            return Drift(status=DriftStatus.GONE, detail="snapshot missing")
        raw = read_text(path)
        expected_sha = str(anc.data.get("sha256", ""))
        fragment = str(loc.data.get("fragment", ""))
        if expected_sha and text_sha256(raw) != expected_sha:
            if fragment and fragment in raw:
                return Drift(
                    status=DriftStatus.MOVED,
                    detail="snapshot updated, fragment still present",
                    new_locator=loc,
                    new_anchor=Anchor(
                        kind=self.kind,
                        data={**anc.data, "sha256": text_sha256(raw)},
                    ),
                )
            return Drift(status=DriftStatus.CHANGED, detail="fragment absent from updated snapshot")
        if fragment and fragment not in raw:
            return Drift(status=DriftStatus.CHANGED, detail="fragment absent from snapshot")
        return Drift(status=DriftStatus.SAME, detail="snapshot intact")

    def source_dates(self, src: Source, cited: list[tuple[Locator, Anchor]]) -> list[SourceDate]:
        return [unknown(NO_PAGE_DATE)] * len(cited)

    def is_servable(
        self, src: Source, anc: Anchor, as_of: date | None = None
    ) -> bool:
        try:
            self._snapshot_path(src, Locator(kind=self.kind, data={}), anc)
            return True
        except FileNotFoundError:
            return False

    def cache_policy(self, src: Source, loc: Locator) -> CachePolicy:
        snap = str(loc.data.get("snapshot") or src.settings.get("snapshot", "snapshot.txt"))
        ok, reason = check_cache_path_admission(snap)
        if not ok:
            return CachePolicy(allowed=False, reason=reason)
        return CachePolicy(allowed=True, key=f"{src.name}:web:{snap}", reason="ok")

    def state(self, src: Source) -> str | None:
        places = [Path(src.location)] if isfile(src.location) else []
        return content_state(*places, *([self.snapshots_dir] if self.snapshots_dir else []))
