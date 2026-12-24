"""Jira REST connector implementing `ConnectorPort` (uses `BinaryAssetCachePort`)."""

from __future__ import annotations

import base64
import os
import urllib.parse
from pathlib import Path
from typing import Any, Callable

from kagkit.adapters.cache.image_cache import DesignImageCache
from kagkit.adapters.connectors._cloud import CloudDoor
from kagkit.adapters.connectors._facts import LEFT_OUT, with_facts
from kagkit.adapters.connectors._http import NotSetUp, safe_get_bytes, safe_get_json
from kagkit.adapters.vcs.inside import write_unit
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
from kagkit.domain.ticket_links import TicketLink, link_of, part_of
from kagkit.ports.protocols import BinaryAssetCachePort

JsonGetter = Callable[[str, dict[str, str]], dict[str, Any]]
BytesGetter = Callable[[str, dict[str, str]], bytes]


def _default_get_json(url: str, headers: dict[str, str]) -> dict[str, Any]:
    return safe_get_json(url, headers, allowed_origin_url=url)


def _default_get_bytes(url: str, headers: dict[str, str]) -> bytes:
    return safe_get_bytes(url, headers, allowed_origin_url=None)


_IN_KOREAN = {"blocks": "이 티켓이 막고 있음", "is blocked by": "이 티켓을 막고 있음"}


def _relation(link: dict[str, Any]) -> str:
    """How this ticket stands to the other one, in the words of the service."""
    kind = link.get("type") or {}
    words = str((kind.get("outward") if link.get("outwardIssue") else kind.get("inward")) or kind.get("name") or "").strip()
    korean = _IN_KOREAN.get(words.lower())
    return f"{words}({korean})" if korean else words


def _links(fields: dict[str, Any]) -> tuple[TicketLink, ...]:
    """What the service itself links the ticket with: its links, its parent and its subtasks."""
    found = [
        link_of(lk.get("type") or {}, bool(lk.get("outwardIssue")), str((lk.get("outwardIssue") or lk.get("inwardIssue") or {}).get("key") or ""))
        for lk in fields.get("issuelinks") or [] if isinstance(lk, dict)
    ]
    found.append(part_of(str((fields.get("parent") or {}).get("key") or ""), parent=True))
    found += [part_of(str((sub or {}).get("key") or ""), parent=False) for sub in fields.get("subtasks") or []]
    return tuple(link for link in found if link)


class JiraConnector:
    kind = "jira"
    reader = "3"  # raise it when the same answer is stored as another text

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
        self._door = CloudDoor("jira", self._get_json, self._get_bytes)
        self._cache = image_cache
        self.left_out: tuple[str, ...] = ()
        self.answer: dict[str, Any] = {}

    def _resolve_base_url(self) -> str:
        raw = self._base_url if self._base_url is not None else os.environ.get("JIRA_BASE_URL", "")
        if not raw and self._get_json is _default_get_json:
            raise NotSetUp(
                "JIRA_BASE_URL environment variable is not set; export JIRA_BASE_URL "
                "and JIRA_TOKEN in a terminal window of your own before syncing Jira tickets."
            )
        return raw.rstrip("/")

    def keep_images_in(self, folder: Path) -> None:
        self._cache = DesignImageCache(folder)

    def _headers(self) -> dict[str, str]:
        tok = self._token if self._token is not None else os.environ.get("JIRA_TOKEN", "")
        email = self._email if self._email is not None else os.environ.get("JIRA_EMAIL", "")
        if not tok and self._get_json is _default_get_json:
            raise NotSetUp(
                "JIRA_TOKEN environment variable is not set; export JIRA_TOKEN "
                "(and JIRA_EMAIL for Cloud Basic auth) in a terminal window of your own."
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
        data = self._door.json(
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

        fields_q = "summary,description,status,labels,components,attachment,issuelinks,updated,parent,subtasks,comment,issuetype"
        data = self._door.json(
            f"{base}/rest/api/3/issue/{urllib.parse.quote(key)}?fields={fields_q}",
            headers,
        )
        fields = data.get("fields") or {}
        summary = " ".join(str(fields.get("summary") or key).split())  # one line: what is below the title is the header
        status_name = str((fields.get("status") or {}).get("name") or "").strip()
        updated = str(fields.get("updated") or "v1").strip()
        uid = unit_id.strip() or sanitize_unit_slug(f"jira-{key.lower()}")

        away: list[str] = []
        desc_md = jira_adf_to_markdown(fields.get("description"), away)
        refusal = refusal_for(source_name, uid, uid, f"{summary}\n{desc_md}")
        if refusal:
            raise RefusedContent(refusal)

        def named(issue: Any) -> str:
            other = str((issue or {}).get("key") or "").strip()
            return f"{other} ({base}/browse/{other})" if other else ""

        links = [lk for lk in fields.get("issuelinks") or [] if isinstance(lk, dict)]
        linked = [(_relation(lk), named(lk.get("outwardIssue") or lk.get("inwardIssue"))) for lk in links]
        facts = {
            "ticket_key": key,
            "status": status_name,
            "parent": named(fields.get("parent")),
            "subtasks": ", ".join(filter(None, map(named, fields.get("subtasks") or []))),
        }
        relations = ", ".join(f"{how} {other}".strip() for how, other in linked if other)
        if relations:  # first, because an answer shows the beginning of a ticket
            desc_md = f"- linked_issues: {relations}\n\n{desc_md}"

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
        unread = 0
        for att in fields.get("attachment") or []:
            if not isinstance(att, dict):
                continue
            fname = str(att.get("filename") or "")
            ext = Path(fname).suffix.lower()
            dl_url = str(att.get("content") or "")
            if ext not in ALLOWED_IMAGE_EXTS or not dl_url:
                unread += 1
                continue
            img_bytes = self._door.bytes(dl_url, headers, base)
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

        comment = fields.get("comment") or {}
        comments = max(int(comment.get("total") or 0), len(comment.get("comments") or []))
        if comments:
            away.append(f"댓글 {comments}개는 읽지 않음")
        if unread:
            away.append(f"그림이 아닌 첨부 {unread}개")
        if int((fields.get("issuetype") or {}).get("hierarchyLevel") or 0) > 0:
            away.append("이 티켓 아래에 든 티켓 목록")
        self.answer = data
        self.left_out = tuple(away)
        facts[LEFT_OUT] = ", ".join(away)
        body = with_facts(ensure_structured_unit_body("jira", desc_md, origin_url=origin_url, extra_meta=facts), facts)

        spec = DesignUnitSpec(
            unit_id=uid,
            title=f"[{key}] {summary}",
            unit_kind="ticket",
            version=updated,
            connector="jira",
            reader=self.reader,
            origin_url=origin_url,
            ticket_key=key,
            ticket_status=status_name,
            ticket_state=str(((fields.get("status") or {}).get("statusCategory") or {}).get("key") or ""),
            links=_links(fields),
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
