"""`design` evidence adapter and external unit-level image cache.

Binary UI/Figma unit images live strictly outside the repository under
`$KAG_CACHE_DIR/design-units/` (or `~/.cache/kag-harness/design-units/`) with
`0700` directory and `0600` file permissions. Only lightweight `.unit.md`
specifications (with relative cache pointers and image/text SHA-256 hashes)
live inside the registered source folder.
"""

from __future__ import annotations

import hashlib
import os
import re
from datetime import date
from pathlib import Path
from typing import Any

from kagkit.adapters.cache.sqlite_cache import default_cache_dir
from kagkit.domain.cache_policy import check_cache_path_admission, has_secret_content
from kagkit.domain.design_unit import (
    MAX_UNIT_DIMENSION_PX,
    DesignUnitSpec,
    inspect_image_bytes,
    parse_unit_markdown,
    sanitize_unit_slug,
)
from kagkit.domain.model import Anchor, CachePolicy, Drift, DriftStatus, Locator, Source

_FIGMA_LOC_RE = re.compile(r"^figma:(?P<file_key>[^/#]+)/(?P<node_id>[^#]+)(?:#(?P<unit_id>.+))?$")
_CONFLUENCE_LOC_RE = re.compile(r"^confluence:(?P<page_id>[^#]+)(?:#(?P<unit_id>.+))?$")
_DESIGN_FILE_UNIT_RE = re.compile(r"^design:(?P<file>[^#]+)#(?P<unit_id>.+)$")
_DESIGN_UNIT_RE = re.compile(r"^design:(?P<unit_id>.+)$")
_PLAIN_FILE_UNIT_RE = re.compile(r"^(?P<file>[^#]+)#(?P<unit_id>.+)$")


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def _unit_snippet(spec: DesignUnitSpec) -> str:
    if spec.title:
        return f"# {spec.title}\n{spec.body}".strip()
    return spec.body.strip()


class DesignImageCache:
    """External `0700`/`0600` image cache for per-unit design screenshots."""

    def __init__(self, cache_dir: str | Path | None = None) -> None:
        base = Path(cache_dir) if cache_dir is not None else default_cache_dir()
        self.root = base / "design-units"

    def store_image(
        self,
        source: str,
        unit_id: str,
        data: bytes,
        ext: str,
        *,
        version: str = "v1",
        max_px: int = MAX_UNIT_DIMENSION_PX,
    ) -> tuple[str, str, int, int]:
        norm_ext = ("." + ext.lstrip(".")).lower()
        width, height = inspect_image_bytes(data, norm_ext, max_px=max_px)
        if norm_ext == ".svg":
            svg_text = data.decode("utf-8")
            if has_secret_content(svg_text):
                raise ValueError("refused_secret in svg")

        img_sha = hashlib.sha256(data).hexdigest()
        src_slug = sanitize_unit_slug(source)
        unit_slug = sanitize_unit_slug(unit_id)
        ver_slug = sanitize_unit_slug(version or "v1")
        rel_path = f"{src_slug}/{unit_slug}@{ver_slug}-{img_sha[:12]}{norm_ext}"

        src_dir = self.root / src_slug
        src_dir.mkdir(parents=True, exist_ok=True)
        for d in (self.root, src_dir):
            try:
                os.chmod(d, 0o700)
            except OSError:
                pass

        dest = self.root / rel_path
        dest.write_bytes(data)
        try:
            os.chmod(dest, 0o600)
        except OSError:
            pass

        return rel_path, img_sha, width, height

    def resolve(self, rel_path: str) -> Path:
        return (self.root / rel_path).resolve()

    def purge(self) -> int:
        if not self.root.is_dir():
            return 0
        removed = 0
        for p in sorted(self.root.rglob("*"), reverse=True):
            if p.is_file():
                p.unlink()
                removed += 1
            elif p.is_dir():
                try:
                    p.rmdir()
                except OSError:
                    pass
        try:
            self.root.rmdir()
        except OSError:
            pass
        return removed


class DesignEvidenceAdapter:
    kind = "design"

    def parse(self, text: str) -> Locator:
        raw = text.strip()
        m = _FIGMA_LOC_RE.match(raw)
        if m:
            file_key = m.group("file_key")
            node_id = m.group("node_id")
            unit_id = (m.group("unit_id") or "").strip()
            return Locator(
                kind=self.kind,
                data={
                    "file": f"{sanitize_unit_slug(unit_id)}.unit.md" if unit_id else "",
                    "unit_id": unit_id,
                    "file_key": file_key,
                    "node_id": node_id,
                },
            )
        m = _CONFLUENCE_LOC_RE.match(raw)
        if m:
            page_id = m.group("page_id").strip()
            unit_id = (m.group("unit_id") or "").strip()
            return Locator(
                kind=self.kind,
                data={
                    "file": f"{sanitize_unit_slug(unit_id)}.unit.md" if unit_id else "",
                    "unit_id": unit_id,
                    "connector": "confluence",
                    "file_key": "",
                    "node_id": "",
                    "page_id": page_id,
                },
            )
        m = _DESIGN_FILE_UNIT_RE.match(raw)
        if m:
            return Locator(
                kind=self.kind,
                data={
                    "file": m.group("file"),
                    "unit_id": m.group("unit_id"),
                    "file_key": "",
                    "node_id": "",
                },
            )
        m = _DESIGN_UNIT_RE.match(raw)
        if m:
            uid = m.group("unit_id").strip()
            return Locator(
                kind=self.kind,
                data={
                    "file": f"{sanitize_unit_slug(uid)}.unit.md",
                    "unit_id": uid,
                    "file_key": "",
                    "node_id": "",
                },
            )
        m = _PLAIN_FILE_UNIT_RE.match(raw)
        if m:
            return Locator(
                kind=self.kind,
                data={
                    "file": m.group("file"),
                    "unit_id": m.group("unit_id"),
                    "file_key": "",
                    "node_id": "",
                },
            )
        raise ValueError(f"cannot parse design locator: {text!r}")

    def format(self, loc: Locator, anc: Anchor) -> str:
        unit_id = str(loc.data.get("unit_id") or anc.data.get("unit_id") or "unit")
        file_key = str(loc.data.get("file_key") or "")
        node_id = str(loc.data.get("node_id") or "")
        page_id = str(loc.data.get("page_id") or "")
        version = str(anc.data.get("version") or "v1")
        img7 = str(anc.data.get("image_sha256") or "")[:7]
        sha7 = str(anc.data.get("sha256") or "")[:7]
        suffix = f"#{img7 or sha7}" if (img7 or sha7) else ""
        if file_key and node_id:
            return f"figma:{file_key}/{node_id} ({unit_id}@{version}){suffix}"
        if page_id:
            return f"confluence:{page_id} ({unit_id}@{version}){suffix}"
        return f"design:{unit_id}@{version}{suffix}"

    def _iter_units(self, src: Source) -> list[tuple[str, DesignUnitSpec, str]]:
        base = Path(src.location).resolve()
        if not base.exists():
            return []
        files = [base] if base.is_file() else sorted(base.rglob("*.unit.md"))
        out: list[tuple[str, DesignUnitSpec, str]] = []
        for p in files:
            if not p.is_file():
                continue
            rel = p.name if base.is_file() else p.relative_to(base).as_posix()
            raw = p.read_text(encoding="utf-8")
            fallback = p.name.split(".", 1)[0]
            spec = parse_unit_markdown(raw, fallback_unit_id=fallback)
            out.append((rel, spec, raw))
        return out

    def _resolve_unit(self, src: Source, loc: Locator) -> tuple[str, DesignUnitSpec, str]:
        units = self._iter_units(src)
        target_file = str(loc.data.get("file") or "")
        target_uid = str(loc.data.get("unit_id") or "")
        target_fk = str(loc.data.get("file_key") or "")
        target_nid = str(loc.data.get("node_id") or "")
        target_pid = str(loc.data.get("page_id") or "")

        if target_file and target_uid:
            for rel, spec, raw in units:
                if rel == target_file and spec.unit_id == target_uid:
                    return rel, spec, raw
        if target_file:
            for rel, spec, raw in units:
                if rel == target_file:
                    return rel, spec, raw
        if target_uid:
            for rel, spec, raw in units:
                if spec.unit_id == target_uid:
                    return rel, spec, raw
        if target_fk and target_nid:
            for rel, spec, raw in units:
                if spec.file_key == target_fk and spec.node_id == target_nid:
                    return rel, spec, raw
        if target_pid:
            for rel, spec, raw in units:
                if spec.page_id == target_pid:
                    return rel, spec, raw
        raise FileNotFoundError(
            f"design unit not found: file={target_file!r} unit_id={target_uid!r} "
            f"figma={target_fk}/{target_nid} page_id={target_pid!r}"
        )

    def read_full(self, src: Source, loc: Locator, anc: Anchor) -> tuple[str, str]:
        _, spec, raw = self._resolve_unit(src, loc)
        return raw, _unit_snippet(spec)

    def read(self, src: Source, loc: Locator, anc: Anchor) -> str:
        _, snippet = self.read_full(src, loc, anc)
        return snippet

    def anchor(self, src: Source, loc: Locator) -> Anchor:
        _, spec, _ = self._resolve_unit(src, loc)
        snippet = _unit_snippet(spec)
        return Anchor(
            kind=self.kind,
            data={
                "unit_id": spec.unit_id,
                "version": spec.version,
                "image_sha256": spec.image_sha256,
                "sha256": _sha256_text(snippet),
            },
        )

    def _build_loc_anc(self, rel: str, spec: DesignUnitSpec) -> tuple[Locator, Anchor]:
        snippet = _unit_snippet(spec)
        loc = Locator(
            kind=self.kind,
            data={
                "file": rel,
                "unit_id": spec.unit_id,
                "unit_kind": spec.unit_kind,
                "connector": spec.connector,
                "file_key": spec.file_key,
                "node_id": spec.node_id,
                "page_id": spec.page_id,
            },
        )
        anc = Anchor(
            kind=self.kind,
            data={
                "unit_id": spec.unit_id,
                "version": spec.version,
                "image_sha256": spec.image_sha256,
                "sha256": _sha256_text(snippet),
            },
        )
        return loc, anc

    def is_current(self, src: Source, loc: Locator, anc: Anchor) -> Drift:
        expected_sha = str(anc.data.get("sha256") or "")
        expected_img = str(anc.data.get("image_sha256") or "")
        expected_ver = str(anc.data.get("version") or "")
        expected_file = str(loc.data.get("file") or "")
        expected_uid = str(loc.data.get("unit_id") or "")

        units = self._iter_units(src)
        matched: tuple[str, DesignUnitSpec, str] | None = None
        if expected_file:
            matched = next((u for u in units if u[0] == expected_file), None)
        if matched is None and expected_uid:
            matched = next((u for u in units if u[1].unit_id == expected_uid), None)
        if matched is None:
            for rel, spec, raw in units:
                cur_sha = _sha256_text(_unit_snippet(spec))
                if cur_sha == expected_sha and spec.image_sha256 == expected_img:
                    new_loc, new_anc = self._build_loc_anc(rel, spec)
                    return Drift(
                        status=DriftStatus.MOVED,
                        detail=f"moved to {rel} ({spec.unit_id})",
                        new_locator=new_loc,
                        new_anchor=new_anc,
                    )
            return Drift(status=DriftStatus.GONE, detail="design unit missing")

        rel, spec, _ = matched
        cur_sha = _sha256_text(_unit_snippet(spec))
        if cur_sha == expected_sha and spec.image_sha256 == expected_img:
            if (
                (expected_file and rel != expected_file)
                or (expected_uid and spec.unit_id != expected_uid)
                or (expected_ver and spec.version != expected_ver)
            ):
                new_loc, new_anc = self._build_loc_anc(rel, spec)
                return Drift(
                    status=DriftStatus.MOVED,
                    detail=f"unit unchanged across relocation/version ({expected_ver or '?'} -> {spec.version})",
                    new_locator=new_loc,
                    new_anchor=new_anc,
                )
            return Drift(status=DriftStatus.SAME, detail="unchanged")

        if spec.image_sha256 != expected_img:
            return Drift(status=DriftStatus.CHANGED, detail="image changed")
        return Drift(status=DriftStatus.CHANGED, detail="spec text changed")

    def is_servable(
        self, src: Source, anc: Anchor, as_of: date | None = None
    ) -> bool:
        expected_sha = str(anc.data.get("sha256") or "")
        expected_img = str(anc.data.get("image_sha256") or "")
        if not expected_sha:
            return False
        for _, spec, _ in self._iter_units(src):
            if (
                _sha256_text(_unit_snippet(spec)) == expected_sha
                and spec.image_sha256 == expected_img
            ):
                return True
        return False

    def cache_policy(self, src: Source, loc: Locator) -> CachePolicy:
        file_candidate = str(loc.data.get("file") or f"{loc.data.get('unit_id', 'unit')}.unit.md")
        ok, reason = check_cache_path_admission(file_candidate)
        if not ok:
            return CachePolicy(allowed=False, reason=reason)
        return CachePolicy(allowed=True, key=f"{src.name}:design:{file_candidate}", reason="ok")
