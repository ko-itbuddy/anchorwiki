"""Read a Jira ticket using REST or the signed-in Atlassian MCP tools."""

from __future__ import annotations

import os
import urllib.parse
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.cache.image_cache import DesignImageCache
from gungye_wiki.adapters.connectors._atlassian import AtlassianConnector
from gungye_wiki.adapters.connectors._unit import refuse, stored_images, written
from gungye_wiki.domain.design_unit import (
    ALLOWED_IMAGE_EXTS,
    MAX_UNIT_DIMENSION_PX,
    DesignUnitSpec,
    normalize_keywords,
    resolve_and_validate_origin_url,
    sanitize_unit_slug,
)
from gungye_wiki.domain.jira_md import jira_adf_to_markdown, parse_jira_url
from gungye_wiki.domain.confluence_md import confluence_storage_to_markdown
from gungye_wiki.domain.kinds import named
from gungye_wiki.domain.tool_output import jira_payload
from gungye_wiki.domain.unit_links import UnitLink, link_of, part_of

_IN_KOREAN = {"blocks": "이 티켓이 막고 있음", "is blocked by": "이 티켓을 막고 있음"}

_READ = frozenset("summary description status labels components attachment issuelinks updated parent subtasks comment issuetype".split())
_KEPT_BY_THE_SERVICE = frozenset(  # counts and dates that nobody wrote, and the project, which is in the key
    "aggregateprogress aggregatetimeestimate aggregatetimeoriginalestimate aggregatetimespent created creator lastViewed progress project "
    "resolutiondate softArchived statusCategory statuscategorychangedate thumbnail timeestimate timeoriginalestimate timespent timetracking "
    "updated votes watcher watches workratio".split()
)


def _says_something(value: Any) -> bool:
    if isinstance(value, dict) and ("total" in value or value.get("type") == "doc"):  # a list in parts, or a text
        return bool(value.get("total") or value.get("content"))
    return value not in (None, "", [], {})


def _unread(answer: dict[str, Any]) -> list[str]:
    """The names, as the site shows them, of the fields that hold something and are not stored."""
    names = answer.get("names") or {}
    return sorted(
        str(names.get(field) or field) for field, value in (answer.get("fields") or {}).items()
        if field not in _READ | _KEPT_BY_THE_SERVICE and _says_something(value)
    )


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
    reader = "4"  # raise it when the same answer is stored as another text

    def parse_target(self, target: str) -> dict[str, Any]:
        base = self._base_url if self._base_url is not None else os.environ.get("JIRA_BASE_URL", "")
        return parse_jira_url(target, base_url=base)

    def current_revision(self, target: dict[str, Any]) -> str | None:
        key = str(target["ticket_key"])
        if self._mcp is not None:
            data = self._mcp_issue(target)
        else:
            base = self._resolve_base_url()
            data = self._door.json(
                f"{base}/rest/api/3/issue/{urllib.parse.quote(key)}?fields=updated",
                self._headers(),
            )
        updated = (data.get("fields") or {}).get("updated")
        return str(updated) if updated else None

    def _mcp_issue(self, target: dict[str, Any]) -> dict[str, Any]:
        key = str(target["ticket_key"])
        raw = self._mcp_call(target, "getJiraIssue", issueIdOrKey=key, view="full")
        issue = jira_payload(raw)
        fields = issue["fields"]
        if str(issue.get("key") or "").upper() != key.upper() or not fields.get("summary"):
            raise ValueError("Atlassian MCP did not return the requested Jira ticket")
        for field in ("status", "issuetype"):
            if isinstance(fields.get(field), str):
                fields[field] = {"name": fields[field]}
        self.left_out = tuple(f"MCP에 {field} 필드 없음" for field in sorted(_READ - fields.keys()))
        return issue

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
        base = self._mcp_base(target) if self._mcp is not None else self._resolve_base_url()
        headers = {} if self._mcp is not None else self._headers()
        raw_origin = str(target.get("origin_url") or f"{base}/browse/{key}")
        origin_url = resolve_and_validate_origin_url("jira", raw_origin, ticket_key=key)

        data = self._mcp_issue(target) if self._mcp is not None else self._door.json(
            f"{base}/rest/api/3/issue/{urllib.parse.quote(key)}?fields=*all&expand=names", headers,
        )
        fields = data.get("fields") or {}
        summary = " ".join(str(fields.get("summary") or key).split())  # one line: what is below the title is the header
        status_name = str((fields.get("status") or {}).get("name") or "").strip()
        updated = str(fields.get("updated") or "v1").strip()
        uid = unit_id.strip() or sanitize_unit_slug(f"jira-{key.lower()}")

        away = list(self.left_out) if self._mcp is not None else []
        description = fields.get("description")
        if self._mcp is not None and data.get("appliedContentFormat") == "html" and isinstance(description, str):
            description, _ = confluence_storage_to_markdown(description, away)
            fields["description"] = description
        desc_md = jira_adf_to_markdown(description, away)
        refuse(source_name, uid, f"{summary}\n{desc_md}")

        def ticket(issue: Any) -> str:
            other = str((issue or {}).get("key") or "").strip()
            return f"{other} ({base}/browse/{other})" if other else ""

        links = [lk for lk in fields.get("issuelinks") or [] if isinstance(lk, dict)]
        linked = [(_relation(lk), ticket(lk.get("outwardIssue") or lk.get("inwardIssue"))) for lk in links]
        facts = {
            "ticket_key": key,
            "status": status_name,
            "issue_type": str((fields.get("issuetype") or {}).get("name") or "").strip(),
            "parent": ticket(fields.get("parent")),
            "subtasks": ", ".join(filter(None, map(ticket, fields.get("subtasks") or []))),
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
        if self._mcp is not None and fields.get("attachment"):
            away.append("MCP의 첨부 파일 본체")
        images, unread = self._issue_images(attached, headers, base, source_name, uid, updated, max_px)

        comment = fields.get("comment") or {}
        comments = max(int(comment.get("total") or 0), len(comment.get("comments") or []))
        if comments:
            away.append(f"댓글 {comments}개는 읽지 않음")
        if unread:
            away.append(f"그림이 아닌 첨부 {unread}개")
        if int((fields.get("issuetype") or {}).get("hierarchyLevel") or 0) > 0:
            away.append("이 티켓 아래에 든 티켓 목록")
        if unread_fields := _unread(data):
            away.append(named(f"내용이 있지만 읽지 않은 칸 {len(unread_fields)}개", unread_fields))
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

    def _issue_images(
        self, attached: list[tuple[str, str]], headers: dict[str, str], base: str,
        source: str, uid: str, version: str, max_px: int,
    ) -> tuple[dict[str, Any], int]:
        if self._mcp is not None:
            return {}, 0
        wanted = [(url, ext) for url, ext in attached if ext in ALLOWED_IMAGE_EXTS and url]
        pictures = ((number, self._door.bytes(url, headers, base), ext) for number, (url, ext) in enumerate(wanted))
        images = stored_images(self._cache or DesignImageCache(), source, uid, pictures, version=version, max_px=max_px)
        return images, len(attached) - len(wanted)
