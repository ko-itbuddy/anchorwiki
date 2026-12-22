"""Jira REST connector implementing `ConnectorPort` (uses `BinaryAssetCachePort`)."""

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
from kagkit.domain.redaction import RefusedContent, refusal_for
from kagkit.domain.design_unit import (
    ALLOWED_IMAGE_EXTS,
    MAX_UNIT_DIMENSION_PX,
    DesignUnitSpec,
    ensure_structured_unit_body,
    normalize_keywords,
    render_unit_markdown,
    resolve_and_validate_origin_url,
    sanitize_unit_slug,
)
from kagkit.domain.jira_md import jira_adf_to_markdown, parse_jira_url
from kagkit.ports.protocols import BinaryAssetCachePort

JsonGetter = Callable[[str, dict[str, str]], dict[str, Any]]
BytesGetter = Callable[[str, dict[str, str]], bytes]


def _default_get_json(url: str, headers: dict[str, str]) -> dict[str, Any]:
    return safe_get_json(url, headers, allowed_origin_url=url)


def _default_get_bytes(url: str, headers: dict[str, str]) -> bytes:
    return safe_get_bytes(url, headers, allowed_origin_url=None)


class JiraConnector:
    kind = "jira"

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
        raw = self._base_url if self._base_url is not None else os.environ.get("JIRA_BASE_URL", "")
        if not raw and self._get_json is _default_get_json:
            raise RuntimeError(
                "JIRA_BASE_URL environment variable is not set; export JIRA_BASE_URL "
                "and JIRA_TOKEN in your shell before syncing Jira tickets."
            )
        return raw.rstrip("/")

    def _headers(self) -> dict[str, str]:
        tok = self._token if self._token is not None else os.environ.get("JIRA_TOKEN", "")
        email = self._email if self._email is not None else os.environ.get("JIRA_EMAIL", "")
        if not tok and self._get_json is _default_get_json:
            raise RuntimeError(
                "JIRA_TOKEN environment variable is not set; export JIRA_TOKEN "
                "(and JIRA_EMAIL for Cloud Basic auth) in your shell."
            )
        if not tok:
            return {}
        if email:
            b64 = base64.b64encode(f"{email}:{tok}".encode("utf-8")).decode("ascii")
            return {"Authorization": f"Basic {b64}"}
        return {"Authorization": f"Bearer {tok}"}

    def parse_target(self, target: str) -> dict[str, Any]:
        base = self._base_url if self._base_url is not None else os.environ.get("JIRA_BASE_URL", "")
        return parse_jira_url(target, base_url=base)

    def current_revision(self, target: dict[str, Any]) -> str | None:
        key = str(target["ticket_key"])
        base = self._resolve_base_url()
        data = self._get_json(
            f"{base}/rest/api/3/issue/{urllib.parse.quote(key)}?fields=updated",
            self._headers(),
        )
        updated = (data.get("fields") or {}).get("updated")
        return str(updated) if updated else None

    def list_units(
        self, target: dict[str, Any], *, max_px: int = MAX_UNIT_DIMENSION_PX
    ) -> list[dict[str, Any]]:
        key = str(target["ticket_key"])
        rev = self.current_revision(target)
        return [
            {
                "ticket_key": key,
                "origin_url": str(target.get("origin_url") or ""),
                "unit_kind": "ticket",
                "version": rev or "v1",
            }
        ]

    def sync_unit(
        self,
        target: dict[str, Any],
        *,
        source_name: str,
        source_dir: str,
        unit_id: str = "",
        max_px: int = MAX_UNIT_DIMENSION_PX,
    ) -> DesignUnitSpec:
        key = str(target["ticket_key"]).upper()
        base = self._resolve_base_url()
        headers = self._headers()
        raw_origin = str(target.get("origin_url") or f"{base}/browse/{key}")
        origin_url = resolve_and_validate_origin_url("jira", raw_origin, ticket_key=key)

        fields_q = "summary,description,status,labels,components,attachment,issuelinks,updated"
        data = self._get_json(
            f"{base}/rest/api/3/issue/{urllib.parse.quote(key)}?fields={fields_q}",
            headers,
        )
        fields = data.get("fields") or {}
        summary = str(fields.get("summary") or key).strip()
        status_name = str((fields.get("status") or {}).get("name") or "").strip()
        updated = str(fields.get("updated") or "v1").strip()
        uid = unit_id.strip() or sanitize_unit_slug(f"jira-{key.lower()}")

        desc_md = jira_adf_to_markdown(fields.get("description"))
        refusal = refusal_for(source_name, uid, uid, f"{summary}\n{desc_md}")
        if refusal:
            raise RefusedContent(refusal)

        linked_refs: list[str] = []
        for lk in fields.get("issuelinks") or []:
            if not isinstance(lk, dict):
                continue
            target_issue = lk.get("outwardIssue") or lk.get("inwardIssue") or {}
            lk_key = str(target_issue.get("key") or "").strip()
            if lk_key:
                linked_refs.append(f"{lk_key} ({base}/browse/{lk_key})")

        extra_meta = {"ticket_key": key, "status": status_name}
        if linked_refs:
            extra_meta["linked_issues"] = ", ".join(linked_refs)
        body = ensure_structured_unit_body("jira", desc_md, origin_url=origin_url, extra_meta=extra_meta)

        labels = [str(x) for x in fields.get("labels") or [] if x]
        comps = [str(c.get("name") or "") for c in fields.get("components") or [] if isinstance(c, dict) and c.get("name")]
        keywords = normalize_keywords([*labels, *comps, status_name] if status_name else [*labels, *comps])

        cache = self._cache or DesignImageCache()
        cached_rel = ""
        img_sha = ""
        width = 0
        height = 0
        extra_rels: list[str] = []
        img_idx = 0
        for att in fields.get("attachment") or []:
            if not isinstance(att, dict):
                continue
            fname = str(att.get("filename") or "")
            ext = Path(fname).suffix.lower()
            dl_url = str(att.get("content") or "")
            if ext not in ALLOWED_IMAGE_EXTS or not dl_url:
                continue
            img_bytes = self._get_bytes(dl_url, filter_headers_for_url(headers, dl_url, base))
            rel, sha, w, h = cache.store_image(
                source_name,
                uid if img_idx == 0 else f"{uid}-{img_idx}",
                img_bytes,
                ext,
                version=updated,
                max_px=max_px,
            )
            if img_idx == 0:
                cached_rel, img_sha, width, height = rel, sha, w, h
            else:
                extra_rels.append(rel)
            img_idx += 1

        spec = DesignUnitSpec(
            unit_id=uid,
            title=f"[{key}] {summary}",
            unit_kind="ticket",
            version=updated,
            connector="jira",
            origin_url=origin_url,
            ticket_key=key,
            ticket_status=status_name,
            image_sha256=img_sha,
            image_width=width,
            image_height=height,
            cached_image_rel=cached_rel,
            extra_images=tuple(extra_rels),
            keywords=keywords,
            body=body,
        )
        out_dir = Path(source_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{sanitize_unit_slug(uid)}.unit.md").write_text(
            render_unit_markdown(spec), encoding="utf-8", newline="\n"
        )
        return spec
