"""`doc` evidence adapter: doc_id#section:paragraph with sha256 or revisioned anchor.

Supports sources exposing a revision number (e.g., remote document tools or design
files with version IDs) via `RevisionedDocPort`. For revisioned docs, the anchor is
`{doc_id, revision, sha256}`, remote text is cached only under section 8 rules, and
remote content is never committed to git or dumps.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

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
from kagkit.ports.protocols import RevisionedDocPort, SourceCache

_PARSE_RE = re.compile(r"^(?P<doc_id>[^#:]+)#(?P<section>[^:]+):(?P<paragraph>\d+)$")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


class FixtureRevisionedDocAdapter:
    """In-memory fixture implementing `RevisionedDocPort` for tests (no live service)."""

    def __init__(self, docs: dict[str, tuple[str, str]] | None = None) -> None:
        # doc_id -> (revision, markdown_text)
        self._docs: dict[str, tuple[str, str]] = dict(docs or {})
        self.revision_calls: dict[str, int] = {}
        self.fetch_calls: dict[str, int] = {}

    def set_doc(self, doc_id: str, revision: str, text: str) -> None:
        self._docs[doc_id] = (revision, text)

    def current_revision(self, src: Source, doc_id: str) -> str | None:
        self.revision_calls[doc_id] = self.revision_calls.get(doc_id, 0) + 1
        entry = self._docs.get(doc_id)
        return entry[0] if entry is not None else None

    def fetch_doc(self, src: Source, doc_id: str, revision: str) -> str:
        self.fetch_calls[doc_id] = self.fetch_calls.get(doc_id, 0) + 1
        entry = self._docs.get(doc_id)
        if entry is None:
            raise FileNotFoundError(f"revisioned doc not found: {doc_id}")
        cur_rev, text = entry
        if revision and cur_rev != revision:
            raise FileNotFoundError(f"revision mismatch for {doc_id}: requested {revision}, current {cur_rev}")
        return text


class DocEvidenceAdapter:
    kind = "doc"

    def __init__(
        self,
        revision_port: RevisionedDocPort | None = None,
        cache: SourceCache | None = None,
    ) -> None:
        self.revision_port = revision_port
        self.cache = cache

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
        rev = anc.data.get("revision")
        sha = str(anc.data.get("sha256", ""))[:7]
        if rev:
            return f"{doc_id}#{section}:{para}@r{rev}:{sha}" if sha else f"{doc_id}#{section}:{para}@r{rev}"
        return f"{doc_id}#{section}:{para}@{sha}" if sha else f"{doc_id}#{section}:{para}"

    def current_revision(self, src: Source, doc_id: str) -> str | None:
        """Cheap per-doc revision check. Returns None for plain unversioned local folders."""
        if self.revision_port is not None:
            return self.revision_port.current_revision(src, doc_id)
        base = Path(src.location).resolve()
        manifest = (base.parent if base.is_file() else base) / ".revisions.json"
        if manifest.is_file():
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
                if isinstance(data, dict) and doc_id in data:
                    return str(data[doc_id])
            except ValueError:
                return None
        return None

    def fetch_doc(self, src: Source, doc_id: str, revision: str) -> str:
        """Implement `RevisionedDocPort.fetch_doc` returning markdown text."""
        text, _ = self.fetch_revisioned_doc(src, doc_id, revision)
        return text

    def fetch_revisioned_doc(
        self, src: Source, doc_id: str, revision: str
    ) -> tuple[str, bool]:
        """Fetch full text for a revisioned doc using §8 cache. Never writes to repo.

        Returns `(text, cache_ok)`.
        """
        cache_key = f"{src.name}|doc|{doc_id}@{revision}|{doc_id}"
        if self.cache is not None:
            cached = self.cache.get(cache_key, doc_id)
            if cached is not None:
                return cached, True

        if self.revision_port is not None:
            full_text = self.revision_port.fetch_doc(src, doc_id, revision)
        else:
            full_text = self._doc_path(src, doc_id).read_text(encoding="utf-8")

        cache_ok = True
        if self.cache is not None:
            ok, _ = self.cache.put(
                cache_key,
                doc_id,
                full_text,
                {
                    "source": src.name,
                    "kind": "doc",
                    "anchor_json": json.dumps(
                        {"doc_id": doc_id, "revision": revision},
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                    "locator_path": doc_id,
                },
                full_text=full_text,
            )
            cache_ok = ok
        return full_text, cache_ok

    def _doc_path(self, src: Source, doc_id: str) -> Path:
        base = Path(src.location).resolve()
        if base.is_file():
            return base
        return base / doc_id

    def _load_raw_doc(self, src: Source, doc_id: str, revision: str | None = None) -> str:
        if revision is not None and self.revision_port is not None:
            text, _ = self.fetch_revisioned_doc(src, doc_id, revision)
            return text
        if self.revision_port is not None:
            rev = self.revision_port.current_revision(src, doc_id)
            if rev is not None:
                text, _ = self.fetch_revisioned_doc(src, doc_id, rev)
                return text
        path = self._doc_path(src, doc_id)
        if not path.is_file():
            raise FileNotFoundError(f"doc not found: {path}")
        return path.read_text(encoding="utf-8")

    def _load_chunks(
        self, src: Source, doc_id: str, revision: str | None = None
    ) -> tuple[str, list[tuple[dict[str, Any], str]]]:
        raw = self._load_raw_doc(src, doc_id, revision=revision)
        return raw, [(c.locator, c.text) for c in chunk_markdown_sections(src.name, doc_id, raw)]

    def read_full(self, src: Source, loc: Locator, anc: Anchor) -> tuple[str, str]:
        doc_id = str(loc.data["doc_id"])
        rev = str(anc.data["revision"]) if anc.data.get("revision") else None
        full, chunks = self._load_chunks(src, doc_id, revision=rev)
        section = str(loc.data.get("section", "root"))
        para = int(loc.data.get("paragraph", 1))
        for cloc, ctext in chunks:
            if cloc.get("section") == section and int(cloc.get("paragraph", 0)) == para:
                return full, ctext
        expected_sha = str(anc.data.get("sha256", ""))
        if expected_sha:
            for _, ctext in chunks:
                if _sha256_text(ctext) == expected_sha:
                    return full, ctext
        raise FileNotFoundError(f"doc block not found: {doc_id}#{section}:{para}")

    def read(self, src: Source, loc: Locator, anc: Anchor) -> str:
        _, snippet = self.read_full(src, loc, anc)
        return snippet

    def anchor(self, src: Source, loc: Locator) -> Anchor:
        doc_id = str(loc.data["doc_id"])
        rev = self.current_revision(src, doc_id)
        anc_stub = Anchor(kind=self.kind, data={"doc_id": doc_id, "revision": rev} if rev else {})
        snippet = self.read(src, loc, anc_stub)
        data: dict[str, Any] = {"sha256": _sha256_text(snippet)}
        if rev is not None:
            data["doc_id"] = doc_id
            data["revision"] = rev
        return Anchor(kind=self.kind, data=data)

    def is_current(self, src: Source, loc: Locator, anc: Anchor) -> Drift:
        doc_id = str(loc.data["doc_id"])
        expected_sha = str(anc.data.get("sha256", ""))
        expected_rev = str(anc.data["revision"]) if anc.data.get("revision") else None
        section = str(loc.data.get("section", "root"))
        para = int(loc.data.get("paragraph", 1))

        cur_rev = self.current_revision(src, doc_id)
        if expected_rev is not None and cur_rev is not None and cur_rev == expected_rev:
            return Drift(status=DriftStatus.SAME, detail=f"revision unchanged ({cur_rev})")

        try:
            _, chunks = self._load_chunks(src, doc_id, revision=cur_rev)
        except FileNotFoundError:
            return Drift(status=DriftStatus.GONE, detail=f"{doc_id} missing")

        new_anc_data: dict[str, Any] = {"sha256": expected_sha}
        if cur_rev is not None:
            new_anc_data["doc_id"] = doc_id
            new_anc_data["revision"] = cur_rev
        new_anc = Anchor(kind=self.kind, data=new_anc_data)

        for cloc, ctext in chunks:
            if cloc.get("section") == section and int(cloc.get("paragraph", 0)) == para:
                if _sha256_text(ctext) == expected_sha:
                    if expected_rev is not None and cur_rev is not None and cur_rev != expected_rev:
                        return Drift(
                            status=DriftStatus.MOVED,
                            detail=f"revision {expected_rev} -> {cur_rev}, block unchanged",
                            new_locator=Locator(kind=self.kind, data=dict(cloc)),
                            new_anchor=new_anc,
                        )
                    return Drift(status=DriftStatus.SAME, detail="unchanged")
                for mloc, mtext in chunks:
                    if _sha256_text(mtext) == expected_sha:
                        return Drift(
                            status=DriftStatus.MOVED,
                            detail=f"moved to {mloc.get('section')}:{mloc.get('paragraph')}",
                            new_locator=Locator(kind=self.kind, data=dict(mloc)),
                            new_anchor=new_anc,
                        )
                return Drift(
                    status=DriftStatus.CHANGED,
                    detail=f"text changed in {doc_id}#{section}:{para}",
                )

        for mloc, mtext in chunks:
            if _sha256_text(mtext) == expected_sha:
                return Drift(
                    status=DriftStatus.MOVED,
                    detail=f"moved to {mloc.get('section')}:{mloc.get('paragraph')}",
                    new_locator=Locator(kind=self.kind, data=dict(mloc)),
                    new_anchor=new_anc,
                )
        return Drift(status=DriftStatus.GONE, detail=f"section {section}:{para} gone")

    def is_servable(
        self, src: Source, anc: Anchor, as_of: date | None = None
    ) -> bool:
        expected_sha = str(anc.data.get("sha256", ""))
        if not expected_sha:
            return False
        doc_id = anc.data.get("doc_id")
        rev = anc.data.get("revision")
        if doc_id and rev and self.revision_port is not None:
            try:
                cur_rev = self.revision_port.current_revision(src, str(doc_id))
                if cur_rev is None:
                    return False
                raw = self._load_raw_doc(src, str(doc_id), revision=cur_rev)
                return any(
                    _sha256_text(c.text) == expected_sha
                    for c in chunk_markdown_sections(src.name, str(doc_id), raw)
                )
            except FileNotFoundError:
                return False

        base = Path(src.location).resolve()
        files = [base] if base.is_file() else sorted(base.rglob("*.md")) + sorted(base.rglob("*.txt"))
        for p in files:
            if not p.is_file():
                continue
            did = p.name if base.is_file() else p.relative_to(base).as_posix()
            raw = p.read_text(encoding="utf-8")
            for c in chunk_markdown_sections(src.name, did, raw):
                if _sha256_text(c.text) == expected_sha:
                    return True
        return False

    def cache_policy(self, src: Source, loc: Locator) -> CachePolicy:
        doc_id = str(loc.data.get("doc_id", ""))
        ok, reason = check_cache_path_admission(doc_id)
        if not ok:
            return CachePolicy(allowed=False, reason=reason)
        return CachePolicy(allowed=True, key=f"{src.name}:doc:{doc_id}", reason="ok")
