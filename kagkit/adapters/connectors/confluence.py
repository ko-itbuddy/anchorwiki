"""Confluence REST connector implementing `ConnectorPort` and `RevisionedDocPort`."""

from __future__ import annotations

import base64
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from kagkit.adapters.cache.image_cache import DesignImageCache
from kagkit.adapters.connectors._http import filter_headers_for_url, safe_get_bytes, safe_get_json
from kagkit.adapters.vcs.inside import write_unit
from kagkit.domain.redaction import RefusedContent, refusal_for
from kagkit.domain.confluence_md import confluence_storage_to_markdown, parse_confluence_url
from kagkit.domain.design_unit import (
    MAX_UNIT_DIMENSION_PX,
    DesignUnitSpec,
    ensure_structured_unit_body,
    normalize_keywords,
    render_unit_markdown,
    resolve_and_validate_origin_url,
    sanitize_unit_slug,
)
from kagkit.domain.model import Source
from kagkit.domain.source_date import moment_of
from kagkit.ports.protocols import BinaryAssetCachePort

JsonGetter = Callable[[str, dict[str, str]], dict[str, Any]]
BytesGetter = Callable[[str, dict[str, str]], bytes]


def _default_get_json(url: str, headers: dict[str, str]) -> dict[str, Any]:
    return safe_get_json(url, headers, allowed_origin_url=url)


def _default_get_bytes(url: str, headers: dict[str, str]) -> bytes:
    return safe_get_bytes(url, headers, allowed_origin_url=None)


class ConfluenceConnector:
    kind = "confluence"

    def __init__(
        self,
        *,
        base_url: str | None = None,
        token: str | None = None,
        email: str | None = None,
        http_get_json: JsonGetter | None = None,
        http_get_bytes: BytesGetter | None = None,
        image_cache: BinaryAssetCachePort | None = None,
    ) -> None:
        self._base_url = base_url
        self._token = token
        self._email = email
        self._get_json = http_get_json or _default_get_json
        self._get_bytes = http_get_bytes or _default_get_bytes
        self._cache = image_cache

    def _resolve_base_url(self) -> str:
        raw = self._base_url if self._base_url is not None else os.environ.get("CONFLUENCE_BASE_URL", "")
        if not raw and self._get_json is _default_get_json:
            raise RuntimeError(
                "CONFLUENCE_BASE_URL environment variable is not set; export CONFLUENCE_BASE_URL "
                "and CONFLUENCE_TOKEN in your shell before syncing Confluence pages."
            )
        return raw.rstrip("/")

    def _headers(self) -> dict[str, str]:
        tok = self._token if self._token is not None else os.environ.get("CONFLUENCE_TOKEN", "")
        email = self._email if self._email is not None else os.environ.get("CONFLUENCE_EMAIL", "")
        if not tok and self._get_json is _default_get_json:
            raise RuntimeError(
                "CONFLUENCE_TOKEN environment variable is not set; export CONFLUENCE_TOKEN "
                "(and CONFLUENCE_EMAIL for Cloud Basic auth) in your shell."
            )
        if not tok:
            return {}
        if email:
            b64 = base64.b64encode(f"{email}:{tok}".encode("utf-8")).decode("ascii")
            return {"Authorization": f"Basic {b64}"}
        return {"Authorization": f"Bearer {tok}"}

    def parse_target(self, target: str) -> dict[str, Any]:
        info = parse_confluence_url(target)
        raw = target.strip()
        if raw.startswith(("http://", "https://")):
            info["origin_url"] = raw
        else:
            base = (self._base_url or os.environ.get("CONFLUENCE_BASE_URL", "")).rstrip("/")
            info["origin_url"] = f"{base}/pages/viewpage.action?pageId={info['page_id']}" if base else ""
        return info

    def _page_revision(self, page_id: str) -> str | None:
        base = self._resolve_base_url()
        data = self._get_json(
            f"{base}/rest/api/content/{urllib.parse.quote(page_id)}?expand=version",
            self._headers(),
        )
        ver = (data.get("version") or {}).get("number")
        return str(ver) if ver is not None else None

    def current_revision(self, target: dict[str, Any] | Source, doc_id: str = "") -> str | None:
        if isinstance(target, Source):
            page_id = parse_confluence_url(doc_id)["page_id"]
        else:
            page_id = str(target["page_id"])
        if not page_id:
            return None
        return self._page_revision(page_id)

    def fetch_doc(self, src: Source, doc_id: str, revision: str) -> str:
        page_id = parse_confluence_url(doc_id)["page_id"]
        if not page_id:
            raise ValueError("Confluence page_id is required for fetch_doc")
        base = self._resolve_base_url()
        data = self._get_json(
            f"{base}/rest/api/content/{urllib.parse.quote(page_id)}?expand=body.storage,version",
            self._headers(),
        )
        cur_ver = str((data.get("version") or {}).get("number") or "").lstrip("v")
        req_ver = str(revision or "").lstrip("v")
        if req_ver and cur_ver and cur_ver != req_ver:
            raise FileNotFoundError(
                f"Confluence revision mismatch for {page_id}: requested {revision}, current {cur_ver}"
            )
        title = str(data.get("title") or f"Page {page_id}")
        xhtml = str(((data.get("body") or {}).get("storage") or {}).get("value") or "")
        md, _ = confluence_storage_to_markdown(xhtml)
        return f"# {title}\n\n{md}\n"

    def list_units(self, target: dict[str, Any], *, max_px: int = MAX_UNIT_DIMENSION_PX) -> list[dict[str, Any]]:
        base = self._resolve_base_url()
        space_key = str(target.get("space_key") or "")
        page_id = str(target.get("page_id") or "")
        if page_id or not space_key:
            rev = self._page_revision(page_id)
            origin_url = str(target.get("origin_url") or f"{base}/pages/viewpage.action?pageId={page_id}")
            return [{"page_id": page_id, "title": target.get("slug") or page_id, "origin_url": origin_url, "unit_kind": "page", "version": f"v{rev}" if rev else "v1"}]
        qs = urllib.parse.urlencode({"spaceKey": space_key, "type": "page", "limit": 50, "expand": "version"})
        data = self._get_json(f"{base}/rest/api/content?{qs}", self._headers())
        out: list[dict[str, Any]] = []
        for item in data.get("results") or []:
            if not isinstance(item, dict):
                continue
            pid = str(item.get("id") or "")
            ver = (item.get("version") or {}).get("number")
            webui = str((item.get("_links") or {}).get("webui") or "")
            origin_url = f"{base}{webui}" if webui.startswith("/") else f"{base}/pages/viewpage.action?pageId={pid}"
            out.append(
                {
                    "page_id": pid,
                    "title": str(item.get("title") or pid),
                    "origin_url": origin_url,
                    "unit_kind": "page",
                    "version": f"v{ver}" if ver is not None else "v1",
                }
            )
        return out

    def sync_unit(
        self,
        target: dict[str, Any],
        *,
        source_name: str,
        source_dir: str,
        unit_id: str = "",
        max_px: int = MAX_UNIT_DIMENSION_PX,
    ) -> DesignUnitSpec:
        page_id = str(target["page_id"])
        if not page_id:
            raise ValueError("Confluence page_id is required; run list_units on the space URL first")
        base = self._resolve_base_url()
        headers = self._headers()
        data = self._get_json(
            f"{base}/rest/api/content/{urllib.parse.quote(page_id)}"
            "?expand=body.storage,version,metadata.labels,children.attachment",
            headers,
        )
        title = str(data.get("title") or f"Page {page_id}").strip()
        ver_num = (data.get("version") or {}).get("number")
        version = f"v{ver_num}" if ver_num is not None else "v1"
        uid = unit_id.strip() or sanitize_unit_slug(str(target.get("slug") or f"confluence-{page_id}"))

        links = data.get("_links") or {}
        api_webui = str(links.get("webui") or "")
        api_base = str(links.get("base") or base).rstrip("/")
        raw_origin = str(target.get("origin_url") or "")
        if not raw_origin:
            raw_origin = f"{api_base}{api_webui}" if api_webui.startswith("/") else f"{base}/pages/viewpage.action?pageId={page_id}"
        origin_url = resolve_and_validate_origin_url("confluence", raw_origin, page_id=page_id)

        xhtml = str(((data.get("body") or {}).get("storage") or {}).get("value") or "")
        raw_body, attached_names = confluence_storage_to_markdown(xhtml)
        refusal = refusal_for(source_name, uid, uid, f"{title}\n{raw_body}")
        if refusal:
            raise RefusedContent(refusal)
        body = ensure_structured_unit_body(
            "confluence",
            raw_body,
            origin_url=origin_url,
            extra_meta={"page_id": page_id},
        )

        labels = [
            str(lb.get("name") or "")
            for lb in ((data.get("metadata") or {}).get("labels") or {}).get("results") or []
            if isinstance(lb, dict)
        ]
        keywords = normalize_keywords(labels)

        att_map: dict[str, str] = {}
        for att in ((data.get("children") or {}).get("attachment") or {}).get("results") or []:
            if not isinstance(att, dict):
                continue
            fname = str(att.get("title") or "")
            dl = ((att.get("_links") or {}).get("download") or "")
            if fname and dl:
                att_map[fname] = f"{base}{dl}" if dl.startswith("/") else str(dl)

        cache = self._cache or DesignImageCache()
        cached_rel = ""
        img_sha = ""
        width = 0
        height = 0
        extra_rels: list[str] = []
        for idx, fname in enumerate(attached_names):
            dl_url = att_map.get(fname)
            if not dl_url:
                continue
            ext = Path(fname).suffix.lower() or ".png"
            img_bytes = self._get_bytes(dl_url, filter_headers_for_url(headers, dl_url, base))
            rel, sha, w, h = cache.store_image(
                source_name,
                uid if idx == 0 else f"{uid}-{idx}",
                img_bytes,
                ext,
                version=version,
                max_px=max_px,
            )
            if idx == 0:
                cached_rel, img_sha, width, height = rel, sha, w, h
            else:
                extra_rels.append(rel)

        spec = DesignUnitSpec(
            unit_id=uid,
            title=title,
            unit_kind="page",
            version=version,
            changed_at=moment_of((data.get("version") or {}).get("when")),
            connector="confluence",
            origin_url=origin_url,
            page_id=page_id,
            image_sha256=img_sha,
            image_width=width,
            image_height=height,
            cached_image_rel=cached_rel,
            extra_images=tuple(extra_rels),
            keywords=keywords,
            body=body,
        )
        write_unit(source_dir, f"{sanitize_unit_slug(uid)}.unit.md", render_unit_markdown(spec))
        return spec
