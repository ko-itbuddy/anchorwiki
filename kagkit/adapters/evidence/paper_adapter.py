"""`paper` evidence adapter: doi/arXiv + page + paragraph with versioned anchor."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

from kagkit.adapters.vcs.git_facts import once
from kagkit.adapters.vcs.source_files import content_state, files_under, read_text, sha256_text, text_sha256
from kagkit.domain.cache_policy import check_cache_path_admission
from kagkit.domain.chunking import chunk_paper_paragraphs
from kagkit.domain.model import (
    Anchor,
    CachePolicy,
    Drift,
    DriftStatus,
    Locator,
    Source,
)
from kagkit.domain.source_date import NO_PAPER_DATE, SourceDate, unknown

_PARSE_RE = re.compile(
    r"^(?P<doi>[^#]+)#p(?P<page>\d+):(?P<paragraph>\d+)(?:@(?P<version>v\d+))?$"
)


def _paragraphs(source: str, doi: str, raw: str) -> list[tuple[dict[str, Any], str]]:
    return once(
        ("paper_paragraphs", source, doi, raw),
        lambda: [(c.locator, c.text) for c in chunk_paper_paragraphs(source, doi, raw)],
    )


def _parse_version_num(ver: str) -> int:
    m = re.search(r"(\d+)", ver)
    return int(m.group(1)) if m else 0


class PaperEvidenceAdapter:
    kind = "paper"

    def parse(self, text: str) -> Locator:
        m = _PARSE_RE.match(text.strip())
        if not m:
            raise ValueError(f"cannot parse paper locator: {text!r}")
        data: dict[str, Any] = {
            "doi": m.group("doi").strip(),
            "page": int(m.group("page")),
            "paragraph": int(m.group("paragraph")),
        }
        if m.group("version"):
            data["version"] = m.group("version")
        return Locator(kind=self.kind, data=data)

    def format(self, loc: Locator, anc: Anchor) -> str:
        doi = str(loc.data.get("doi", ""))
        page = int(loc.data.get("page", 1))
        para = int(loc.data.get("paragraph", 1))
        ver = str(anc.data.get("version", loc.data.get("version", "v1")))
        return f"{doi}#p{page}:{para}@{ver}"

    def _paper_files(self, src: Source) -> list[tuple[str, Path]]:
        base = Path(src.location).resolve()
        files = files_under(base, "*.txt", "*.md")
        out: list[tuple[str, Path]] = []
        for p in files:
            m = re.search(r"(v\d+)$", p.stem)
            ver = m.group(1) if m else str(src.settings.get("version", "v1"))
            out.append((ver, p))
        out.sort(key=lambda pair: (_parse_version_num(pair[0]), pair[1].name))
        return out

    def _load_version(self, src: Source, doi: str, version: str | None = None) -> tuple[str, str, list[tuple[dict[str, Any], str]]]:
        files = self._paper_files(src)
        if not files:
            raise FileNotFoundError(f"no paper files in {src.location}")
        chosen = files[-1]
        if version:
            for ver, p in files:
                if ver == version:
                    chosen = (ver, p)
                    break
        ver, p = chosen
        raw = read_text(p)
        chunks = _paragraphs(src.name, doi, raw)
        return ver, raw, chunks

    def read_full(self, src: Source, loc: Locator, anc: Anchor) -> tuple[str, str]:
        doi = str(loc.data.get("doi", ""))
        page = int(loc.data.get("page", 1))
        para = int(loc.data.get("paragraph", 1))
        ver = str(anc.data.get("version", "")) or None
        _, raw, chunks = self._load_version(src, doi, ver)
        for cloc, ctext in chunks:
            if int(cloc["page"]) == page and int(cloc["paragraph"]) == para:
                return raw, ctext
        raise FileNotFoundError(f"paper paragraph not found: {doi}#p{page}:{para}")

    def read(self, src: Source, loc: Locator, anc: Anchor) -> str:
        _, snippet = self.read_full(src, loc, anc)
        return snippet

    def anchor(self, src: Source, loc: Locator) -> Anchor:
        doi = str(loc.data.get("doi", ""))
        ver, raw, chunks = self._load_version(src, doi, str(loc.data.get("version", "")) or None)
        page = int(loc.data.get("page", 1))
        para = int(loc.data.get("paragraph", 1))
        para_sha = ""
        for cloc, ctext in chunks:
            if int(cloc["page"]) == page and int(cloc["paragraph"]) == para:
                para_sha = sha256_text(ctext)
                break
        if not para_sha:
            raise FileNotFoundError(f"paper paragraph not found: {doi}#p{page}:{para}")
        return Anchor(
            kind=self.kind,
            data={"version": ver, "sha256": text_sha256(raw), "paragraph_sha256": para_sha},
        )

    def is_current(self, src: Source, loc: Locator, anc: Anchor) -> Drift:
        doi = str(loc.data.get("doi", ""))
        page = int(loc.data.get("page", 1))
        para = int(loc.data.get("paragraph", 1))
        anc_ver = str(anc.data.get("version", "v1"))
        expected_file_sha = str(anc.data.get("sha256", ""))
        expected_para_sha = str(anc.data.get("paragraph_sha256", ""))

        files = self._paper_files(src)
        if not files:
            return Drift(status=DriftStatus.GONE, detail="paper source empty")

        matched_file = next((p for v, p in files if v == anc_ver), None)
        latest_ver, latest_path = files[-1]
        if matched_file is None:
            return Drift(status=DriftStatus.GONE, detail=f"version {anc_ver} gone")

        raw = read_text(matched_file)
        cur_file_sha = text_sha256(raw)
        if expected_file_sha and cur_file_sha != expected_file_sha:
            return Drift(status=DriftStatus.CHANGED, detail=f"file hash changed for {anc_ver}")

        if _parse_version_num(latest_ver) > _parse_version_num(anc_ver):
            latest_raw = read_text(latest_path)
            return Drift(
                status=DriftStatus.SUPERSEDED,
                detail=f"newer version {latest_ver} available",
                new_anchor=Anchor(
                    kind=self.kind,
                    data={"version": latest_ver, "sha256": text_sha256(latest_raw)},
                ),
            )

        chunks = _paragraphs(src.name, doi, raw)
        for cloc, ctext in chunks:
            if int(cloc["page"]) == page and int(cloc["paragraph"]) == para:
                if not expected_para_sha or sha256_text(ctext) == expected_para_sha:
                    return Drift(status=DriftStatus.SAME, detail="unchanged")
                return Drift(status=DriftStatus.CHANGED, detail=f"paragraph p{page}:{para} changed")
        for mloc, mtext in chunks:
            if expected_para_sha and sha256_text(mtext) == expected_para_sha:
                return Drift(
                    status=DriftStatus.MOVED,
                    detail=f"moved to p{mloc['page']}:{mloc['paragraph']}",
                    new_locator=Locator(kind=self.kind, data=dict(mloc)),
                    new_anchor=anc,
                )
        return Drift(status=DriftStatus.GONE, detail=f"paragraph p{page}:{para} gone")

    def source_dates(self, src: Source, cited: list[tuple[Locator, Anchor]]) -> list[SourceDate]:
        return [unknown(NO_PAPER_DATE)] * len(cited)

    def is_servable(
        self, src: Source, anc: Anchor, as_of: date | None = None
    ) -> bool:
        return True

    def cache_policy(self, src: Source, loc: Locator) -> CachePolicy:
        files = self._paper_files(src)
        if not files:
            return CachePolicy(allowed=False, reason="paper file missing")
        name = files[-1][1].name
        ok, reason = check_cache_path_admission(name)
        if not ok:
            return CachePolicy(allowed=False, reason=reason)
        return CachePolicy(allowed=True, key=f"{src.name}:paper:{name}", reason="ok")

    def state(self, src: Source) -> str | None:
        return content_state(Path(src.location).resolve())
