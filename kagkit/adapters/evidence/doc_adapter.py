"""`doc` evidence adapter: doc_id#section:paragraph with content sha256 anchor."""

from __future__ import annotations

import hashlib
import re
from datetime import date
from pathlib import Path

from kagkit.domain.cache_policy import check_cache_path_admission
from kagkit.domain.chunking import chunk_markdown_sections
from kagkit.domain.model import (
    Anchor,
    CachePolicy,
    Drift,
    DriftStatus,
    Locator,
    Source,
)

_PARSE_RE = re.compile(r"^(?P<doc_id>[^#:]+)#(?P<section>[^:]+):(?P<paragraph>\d+)$")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


class DocEvidenceAdapter:
    kind = "doc"

    def parse(self, text: str) -> Locator:
        m = _PARSE_RE.match(text.strip())
        if not m:
            raise ValueError(f"cannot parse doc locator: {text!r}")
        return Locator(
            kind=self.kind,
            data={
                "doc_id": m.group("doc_id"),
                "section": m.group("section"),
                "paragraph": int(m.group("paragraph")),
            },
        )

    def format(self, loc: Locator, anc: Anchor) -> str:
        doc_id = loc.data.get("doc_id", "")
        section = loc.data.get("section", "root")
        para = loc.data.get("paragraph", 1)
        sha = str(anc.data.get("sha256", ""))[:7]
        return f"{doc_id}#{section}:{para}@{sha}" if sha else f"{doc_id}#{section}:{para}"

    def _doc_path(self, src: Source, doc_id: str) -> Path:
        base = Path(src.location).resolve()
        if base.is_file():
            return base
        return base / doc_id

    def _load_chunks(self, src: Source, doc_id: str) -> list[tuple[dict[str, object], str]]:
        path = self._doc_path(src, doc_id)
        if not path.is_file():
            raise FileNotFoundError(f"doc not found: {path}")
        raw = path.read_text(encoding="utf-8")
        return [(c.locator, c.text) for c in chunk_markdown_sections(src.name, doc_id, raw)]

    def read_full(self, src: Source, loc: Locator, anc: Anchor) -> tuple[str, str]:
        doc_id = str(loc.data["doc_id"])
        path = self._doc_path(src, doc_id)
        full = path.read_text(encoding="utf-8")
        section = str(loc.data.get("section", "root"))
        para = int(loc.data.get("paragraph", 1))
        for cloc, ctext in self._load_chunks(src, doc_id):
            if cloc.get("section") == section and int(cloc.get("paragraph", 0)) == para:
                return full, ctext
        expected_sha = str(anc.data.get("sha256", ""))
        if expected_sha:
            for _, ctext in self._load_chunks(src, doc_id):
                if _sha256_text(ctext) == expected_sha:
                    return full, ctext
        raise FileNotFoundError(f"doc block not found: {doc_id}#{section}:{para}")

    def read(self, src: Source, loc: Locator, anc: Anchor) -> str:
        _, snippet = self.read_full(src, loc, anc)
        return snippet

    def anchor(self, src: Source, loc: Locator) -> Anchor:
        snippet = self.read(src, loc, Anchor(kind=self.kind, data={}))
        return Anchor(kind=self.kind, data={"sha256": _sha256_text(snippet)})

    def is_current(self, src: Source, loc: Locator, anc: Anchor) -> Drift:
        doc_id = str(loc.data["doc_id"])
        expected_sha = str(anc.data.get("sha256", ""))
        section = str(loc.data.get("section", "root"))
        para = int(loc.data.get("paragraph", 1))
        try:
            chunks = self._load_chunks(src, doc_id)
        except FileNotFoundError:
            return Drift(status=DriftStatus.GONE, detail=f"{doc_id} missing")

        for cloc, ctext in chunks:
            if cloc.get("section") == section and int(cloc.get("paragraph", 0)) == para:
                if _sha256_text(ctext) == expected_sha:
                    return Drift(status=DriftStatus.SAME, detail="unchanged")
                # Check if same block moved elsewhere in the doc.
                for mloc, mtext in chunks:
                    if _sha256_text(mtext) == expected_sha:
                        return Drift(
                            status=DriftStatus.MOVED,
                            detail=f"moved to {mloc.get('section')}:{mloc.get('paragraph')}",
                            new_locator=Locator(kind=self.kind, data=dict(mloc)),
                            new_anchor=anc,
                        )
                return Drift(status=DriftStatus.CHANGED, detail=f"text changed in {doc_id}#{section}:{para}")

        for mloc, mtext in chunks:
            if _sha256_text(mtext) == expected_sha:
                return Drift(
                    status=DriftStatus.MOVED,
                    detail=f"moved to {mloc.get('section')}:{mloc.get('paragraph')}",
                    new_locator=Locator(kind=self.kind, data=dict(mloc)),
                    new_anchor=anc,
                )
        return Drift(status=DriftStatus.GONE, detail=f"section {section}:{para} gone")

    def is_servable(
        self, src: Source, anc: Anchor, as_of: date | None = None
    ) -> bool:
        expected_sha = str(anc.data.get("sha256", ""))
        if not expected_sha:
            return False
        base = Path(src.location).resolve()
        files = [base] if base.is_file() else sorted(base.rglob("*.md")) + sorted(base.rglob("*.txt"))
        for p in files:
            if not p.is_file():
                continue
            doc_id = p.name if base.is_file() else p.relative_to(base).as_posix()
            raw = p.read_text(encoding="utf-8")
            for c in chunk_markdown_sections(src.name, doc_id, raw):
                if _sha256_text(c.text) == expected_sha:
                    return True
        return False

    def cache_policy(self, src: Source, loc: Locator) -> CachePolicy:
        doc_id = str(loc.data.get("doc_id", ""))
        ok, reason = check_cache_path_admission(doc_id)
        if not ok:
            return CachePolicy(allowed=False, reason=reason)
        return CachePolicy(allowed=True, key=f"{src.name}:doc:{doc_id}", reason="ok")
