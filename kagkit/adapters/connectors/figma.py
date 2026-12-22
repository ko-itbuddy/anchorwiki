"""Figma REST connector implementing `ConnectorPort` (uses `BinaryAssetCachePort`)."""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from kagkit.adapters.cache.image_cache import DesignImageCache
from kagkit.adapters.connectors._http import safe_get_bytes, safe_get_json
from kagkit.domain.redaction import RefusedContent, refusal_for
from kagkit.domain.design_unit import (
    MAX_UNIT_DIMENSION_PX,
    DesignUnitSpec,
    ensure_structured_unit_body,
    normalize_keywords,
    parse_figma_url,
    render_unit_markdown,
    resolve_and_validate_origin_url,
    sanitize_unit_slug,
)
from kagkit.ports.protocols import BinaryAssetCachePort

JsonGetter = Callable[[str, dict[str, str]], dict[str, Any]]
BytesGetter = Callable[[str, dict[str, str]], bytes]


def _default_get_json(url: str, headers: dict[str, str]) -> dict[str, Any]:
    return safe_get_json(url, headers, allowed_origin_url=url)


def _default_get_bytes(url: str, headers: dict[str, str]) -> bytes:
    return safe_get_bytes(url, headers, allowed_origin_url=None)


def _collect_text_snippets(node: dict[str, Any], out: list[str], limit: int = 30) -> None:
    if len(out) >= limit:
        return
    if node.get("type") == "TEXT":
        chars = str(node.get("characters") or "").strip()
        if chars:
            out.append(chars)
    for child in node.get("children") or []:
        if isinstance(child, dict):
            _collect_text_snippets(child, out, limit)


def _kind_from_figma_type(ftype: str) -> str:
    up = ftype.upper()
    if up in ("COMPONENT", "COMPONENT_SET", "INSTANCE"):
        return "component"
    if up == "SECTION":
        return "section"
    return "screen"


class FigmaConnector:
    kind = "figma"

    def __init__(
        self,
        *,
        token: str | None = None,
        api_base: str = "https://api.figma.com/v1",
        http_get_json: JsonGetter | None = None,
        http_get_bytes: BytesGetter | None = None,
        image_cache: BinaryAssetCachePort | None = None,
    ) -> None:
        self._token = token
        self._api_base = api_base.rstrip("/")
        self._get_json = http_get_json or _default_get_json
        self._get_bytes = http_get_bytes or _default_get_bytes
        self._cache = image_cache

    def _headers(self) -> dict[str, str]:
        tok = self._token if self._token is not None else os.environ.get("FIGMA_TOKEN", "")
        if not tok and self._get_json is _default_get_json:
            raise RuntimeError(
                "FIGMA_TOKEN environment variable is not set; export FIGMA_TOKEN in your shell "
                "or use the zero-token `figma-read` MCP / local export workflow."
            )
        return {"X-Figma-Token": tok} if tok else {}

    def parse_target(self, target: str) -> dict[str, Any]:
        raw = target.strip()
        if raw.startswith(("http://", "https://")):
            info = parse_figma_url(raw)
            info["origin_url"] = raw
            return info
        if raw.lower().startswith("figma:"):
            raw = raw[6:].strip()
        if "/" in raw:
            fk, nid = raw.split("/", 1)
            fk = fk.strip()
            nid_raw = nid.strip()
            nid_norm = nid_raw.replace("-", ":") if nid_raw.count("-") == 1 and ":" not in nid_raw and all(p.isdigit() for p in nid_raw.split("-")) else nid_raw
            safe_nid = sanitize_unit_slug(nid_norm)
            return {
                "file_key": fk,
                "node_id": nid_norm,
                "safe_node_id": safe_nid,
                "has_node_id": True,
                "origin_url": f"https://www.figma.com/design/{fk}/unit?node-id={safe_nid}",
            }
        return {
            "file_key": raw,
            "node_id": "",
            "safe_node_id": "",
            "has_node_id": False,
            "origin_url": f"https://www.figma.com/design/{raw}",
        }

    def current_revision(self, target: dict[str, Any]) -> str | None:
        file_key = str(target["file_key"])
        data = self._get_json(f"{self._api_base}/files/{file_key}?depth=1", self._headers())
        ver = data.get("version")
        return str(ver) if ver is not None else None

    def list_units(
        self, target: dict[str, Any], *, max_px: int = MAX_UNIT_DIMENSION_PX
    ) -> list[dict[str, Any]]:
        file_key = str(target["file_key"])
        data = self._get_json(f"{self._api_base}/files/{file_key}?depth=2", self._headers())
        units: list[dict[str, Any]] = []
        doc = data.get("document") or {}
        for page in doc.get("children") or []:
            if not isinstance(page, dict):
                continue
            page_name = str(page.get("name") or "")
            for child in page.get("children") or []:
                if not isinstance(child, dict):
                    continue
                ctype = str(child.get("type") or "")
                if ctype not in ("FRAME", "COMPONENT", "COMPONENT_SET", "SECTION"):
                    continue
                bbox = child.get("absoluteBoundingBox") or {}
                width = int(round(float(bbox.get("width") or 0)))
                height = int(round(float(bbox.get("height") or 0)))
                nid = str(child.get("id") or "")
                safe_nid = sanitize_unit_slug(nid) if nid else ""
                units.append(
                    {
                        "page": page_name,
                        "node_id": nid,
                        "name": str(child.get("name") or nid),
                        "unit_kind": _kind_from_figma_type(ctype),
                        "width": width,
                        "height": height,
                        "within_unit_limit": (width <= max_px and height <= max_px),
                        "origin_url": f"https://www.figma.com/design/{file_key}/unit?node-id={safe_nid}",
                    }
                )
        return units

    def sync_unit(
        self,
        target: dict[str, Any],
        *,
        source_name: str,
        source_dir: str,
        unit_id: str = "",
        max_px: int = MAX_UNIT_DIMENSION_PX,
    ) -> DesignUnitSpec:
        file_key = str(target["file_key"])
        node_id = str(target.get("node_id") or "")
        if not node_id:
            raise ValueError("Figma node_id is required; run list_units first and choose a Frame/Component")

        origin_url = resolve_and_validate_origin_url(
            "figma",
            str(target.get("origin_url") or ""),
            file_key=file_key,
            node_id=node_id,
        )
        headers = self._headers()
        enc_id = urllib.parse.quote(node_id, safe="")
        meta = self._get_json(f"{self._api_base}/files/{file_key}/nodes?ids={enc_id}", headers)
        ver = str(meta.get("version") or "v1")
        node_entry = (meta.get("nodes") or {}).get(node_id) or {}
        doc = node_entry.get("document") or {}
        if not doc:
            raise FileNotFoundError(f"Figma node not found: {file_key}/{node_id}")

        title = str(doc.get("name") or node_id).strip()
        raw_type = str(doc.get("type") or "FRAME").upper()
        if raw_type in ("CANVAS", "DOCUMENT"):
            raise ValueError(
                f"Figma node {file_key}/{node_id} is type {raw_type}; select a unit SECTION/FRAME/COMPONENT/COMPONENT_SET instead"
            )
        bbox = doc.get("absoluteBoundingBox") or {}
        if bbox:
            bw = int(round(float(bbox.get("width") or 0)))
            bh = int(round(float(bbox.get("height") or 0)))
            if bw > max_px or bh > max_px:
                raise ValueError(
                    f"Figma node {file_key}/{node_id} bounding box {bw}x{bh} exceeds max_px ({max_px})"
                )
        unit_kind = _kind_from_figma_type(raw_type)
        uid = unit_id.strip() or sanitize_unit_slug(f"{title}-{node_id}")
        snippets: list[str] = []
        desc = str((doc.get("description") or "")).strip()
        if desc:
            snippets.append(desc)
        _collect_text_snippets(doc, snippets)
        raw_body = "\n".join(f"- {s}" for s in snippets) if snippets else f"Figma node {node_id}"
        refusal = refusal_for(source_name, uid, uid, f"{title}\n{raw_body}")
        if refusal:
            raise RefusedContent(refusal)
        body = ensure_structured_unit_body(
            "figma",
            raw_body,
            origin_url=origin_url,
            extra_meta={"node_id": f"{file_key}/{node_id}"},
        )

        img_resp = self._get_json(f"{self._api_base}/images/{file_key}?ids={enc_id}&format=png", headers)
        img_url = (img_resp.get("images") or {}).get(node_id)
        cached_rel = ""
        img_sha = ""
        width = 0
        height = 0
        if img_url:
            png_bytes = self._get_bytes(str(img_url), {})
            cache = self._cache or DesignImageCache()
            cached_rel, img_sha, width, height = cache.store_image(
                source_name, uid, png_bytes, ".png", version=ver, max_px=max_px
            )

        keywords = normalize_keywords([title, unit_kind, *(s for s in snippets[:3] if len(s) <= 24)])
        spec = DesignUnitSpec(
            unit_id=uid,
            title=title,
            unit_kind=unit_kind,
            version=ver,
            connector="figma",
            origin_url=origin_url,
            file_key=file_key,
            node_id=node_id,
            image_sha256=img_sha,
            image_width=width,
            image_height=height,
            cached_image_rel=cached_rel,
            keywords=keywords,
            body=body,
        )
        out_dir = Path(source_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{sanitize_unit_slug(uid)}.unit.md").write_text(
            render_unit_markdown(spec), encoding="utf-8", newline="\n"
        )
        return spec
