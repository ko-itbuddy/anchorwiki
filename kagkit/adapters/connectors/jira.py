"""Jira REST connector implementing `ConnectorPort` (uses `BinaryAssetCachePort`)."""

from __future__ import annotations

import os
import urllib.parse
from pathlib import Path
from typing import Any

from kagkit.adapters.cache.image_cache import DesignImageCache
from kagkit.adapters.connectors._atlassian import AtlassianConnector
from kagkit.adapters.connectors._unit import refuse, stored_images, written
from kagkit.domain.design_unit import (
    ALLOWED_IMAGE_EXTS,
    MAX_UNIT_DIMENSION_PX,
    DesignUnitSpec,
    normalize_keywords,
    resolve_and_validate_origin_url,
    sanitize_unit_slug,
)
from kagkit.domain.jira_md import jira_adf_to_markdown, parse_jira_url
from kagkit.domain.unit_links import UnitLink, link_of, part_of

_IN_KOREAN = {"blocks": "이 티켓이 막고 있음", "is blocked by": "이 티켓을 막고 있음"}


def _relation(link: dict[str, Any]) -> str:
    """How this ticket stands to the other one, in the words of the service."""
    kind = link.get("type") or {}
    words = str((kind.get("outward") if link.get("outwardIssue") else kind.get("inward")) or kind.get("name") or "").strip()
    korean = _IN_KOREAN.get(words.lower())
    return f"{words}({korean})" if korean else words


def _links(fields: dict[str, Any]) -> tuple[UnitLink, ...]:
    """What the service itself links the ticket with: its links, its parent and its subtasks."""
    found = [
        link_of(lk.get("type") or {}, bool(lk.get("outwardIssue")), str((lk.get("outwardIssue") or lk.get("inwardIssue") or {}).get("key") or ""))
        for lk in fields.get("issuelinks") or [] if isinstance(lk, dict)
    ]
    found.append(part_of(str((fields.get("parent") or {}).get("key") or ""), parent=True))
    found += [part_of(str((sub or {}).get("key") or ""), parent=False) for sub in fields.get("subtasks") or []]
    return tuple(link for link in found if link)


class JiraConnector(AtlassianConnector):
    kind = "jira"
    holds = "Jira tickets"
    reader = "3"  # raise it when the same answer is stored as another text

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
        refuse(source_name, uid, f"{summary}\n{desc_md}")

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

        attached = [
            (str(att.get("content") or ""), Path(str(att.get("filename") or "")).suffix.lower())
            for att in fields.get("attachment") or [] if isinstance(att, dict)
        ]
        wanted = [(url, ext) for url, ext in attached if ext in ALLOWED_IMAGE_EXTS and url]
        unread = len(attached) - len(wanted)
        pictures = ((number, self._door.bytes(url, headers, base), ext) for number, (url, ext) in enumerate(wanted))
        images = stored_images(self._cache or DesignImageCache(), source_name, uid, pictures, version=updated, max_px=max_px)

        comment = fields.get("comment") or {}
        comments = max(int(comment.get("total") or 0), len(comment.get("comments") or []))
        if comments:
            away.append(f"댓글 {comments}개는 읽지 않음")
        if unread:
            away.append(f"그림이 아닌 첨부 {unread}개")
        if int((fields.get("issuetype") or {}).get("hierarchyLevel") or 0) > 0:
            away.append("이 티켓 아래에 든 티켓 목록")
        self.answer = data
        return written(
            self, source_dir, uid=uid, origin_url=origin_url, raw_body=desc_md, facts=facts, left_out=away,
            title=f"[{key}] {summary}",
            unit_kind="ticket",
            version=updated,
            ticket_key=key,
            ticket_status=status_name,
            ticket_state=str(((fields.get("status") or {}).get("statusCategory") or {}).get("key") or ""),
            links=_links(fields),
            keywords=keywords,
            **images,
        )
