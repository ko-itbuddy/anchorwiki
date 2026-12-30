"""Store a complete response saved by a tool client, without calling the service."""

from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from kagkit.adapters.connectors._unit import refuse
from kagkit.adapters.connectors.amplitude import CodeSources, linked_event_body
from kagkit.adapters.system.any_link import is_link
from kagkit.adapters.vcs.inside import refuse_link_out, write_unit
from kagkit.domain.confluence_md import parse_confluence_url
from kagkit.domain.design_unit import (
    DesignUnitSpec, parse_figma_url, parse_unit_markdown, render_unit_markdown, sanitize_unit_slug,
)
from kagkit.domain.jira_md import parse_jira_url
from kagkit.domain.marketing_md import marketing_document, marketing_url
from kagkit.domain.redaction import Refusal, RefusedContent
from kagkit.domain.tool_output import (
    MAX_TOOL_BYTES, confluence_payload, jira_payload, object_of, read_tool_output,
)


def _revision(payload: dict[str, Any]) -> str:
    version = payload.get("revision") or payload.get("version") or payload.get("lastModified")
    if isinstance(version, dict):
        version = version.get("number")
    return str(version) if isinstance(version, (str, int)) and not isinstance(version, bool) else ""


def _figma_spec(payload: dict[str, Any], url: str) -> DesignUnitSpec:
    target = parse_figma_url(url)
    file_key, node_id = str(target["file_key"]), str(target["node_id"])
    if not node_id:
        raise ValueError("Figma tool imports need a URL with a node ID")
    node = object_of(payload.get("document"))
    nodes = object_of(payload.get("nodes"))
    if nodes and not node:
        node = object_of(object_of(next(iter(nodes.values()))).get("document"))
    if node and node_id != str(node.get("id") or "").replace("-", ":"):
        raise ValueError("the Figma document does not match the node in the URL")
    if payload.get("file_key", file_key) != file_key:
        raise ValueError("the Figma document does not match the file in the URL")
    title = str(node.get("name") or f"Figma {node_id}")
    uid = f"figma-{file_key}-{node_id}"
    return DesignUnitSpec(sanitize_unit_slug(uid), title, unit_kind="screen", version=_revision(payload),
                          file_key=file_key, node_id=node_id)


def _tool_spec(kind: str, payload: dict[str, Any], url: str, code_sources: CodeSources) -> DesignUnitSpec:
    if kind == "figma":
        return _figma_spec(payload, url)
    if kind == "jira":
        target = parse_jira_url(url)
        key = str(target["ticket_key"])
        issue = jira_payload(payload)
        if str(issue.get("key") or issue.get("ticket_key") or key).upper() != key:
            raise ValueError("the Jira response does not match the ticket in the URL")
        fields = issue["fields"]
        return DesignUnitSpec(target["slug"], str(fields.get("summary") or key), unit_kind="ticket",
                              version=_revision(issue) or str(fields.get("updated") or ""), ticket_key=key)
    if kind == "confluence":
        target = parse_confluence_url(url)
        page = confluence_payload(payload)
        pid = target["page_id"]
        if not pid or str(page.get("id") or page.get("contentId") or page.get("page_id") or pid) != pid:
            raise ValueError("the Confluence response does not match a page in the URL")
        return DesignUnitSpec(target["slug"], str(page.get("title") or f"Page {pid}"), unit_kind="page",
                              version=_revision(page), page_id=pid)
    doc = marketing_document(kind, payload)
    place = doc.origin_url or marketing_url(url)
    digest = hashlib.sha256(place.encode()).hexdigest()[:16]
    return DesignUnitSpec(f"{kind}-{digest}", doc.title, unit_kind="page", version=doc.revision,
                          origin_url=place, body=linked_event_body(doc, code_sources), keywords=doc.keywords)


def _same_revision(previous: DesignUnitSpec, spec: DesignUnitSpec) -> bool:
    if previous.connector != spec.connector:
        return False
    if spec.connector == "figma":
        return (previous.file_key, previous.node_id, previous.version) == (spec.file_key, spec.node_id, spec.version)
    if previous.origin_url != spec.origin_url:
        return False
    if spec.connector == "confluence":
        return previous.version.removeprefix("v") == spec.version.removeprefix("v")
    if spec.connector in ("amplitude", "braze") and previous.body != spec.body.strip():
        return False
    return previous.version == spec.version


def _existing_revision(path: Path, spec: DesignUnitSpec) -> Path | None:
    if path.is_file() and _same_revision(parse_unit_markdown(path.read_text(encoding="utf-8")), spec):
        return path
    if spec.connector == "figma":
        for legacy in sorted(path.parent.glob("*.unit.md")):
            if legacy != path and not is_link(legacy) and legacy.is_file():
                try:
                    with legacy.open(encoding="utf-8") as handle:
                        header, _, _ = handle.read(8192).partition("\n\n")
                except (OSError, UnicodeError):
                    continue
                if _same_revision(parse_unit_markdown(header), spec):
                    return legacy
    return None


def _render(spec: DesignUnitSpec, raw: str, received: str) -> str:
    header, _, body = render_unit_markdown(spec).partition("\n\n")
    if not raw:
        return f"{header.rstrip()}\nretrieved_at: {received}\n\n{body}"
    longest = max((len(run.group()) for run in re.finditer(r"`+", raw)), default=0)
    fence = "`" * max(3, longest + 1)
    end = "" if raw.endswith("\n") else "\n"
    return f"{header.rstrip()}\nretrieved_at: {received}\nraw_bytes: {len(raw.encode())}\n\n{fence}\n{raw}{end}{fence}\n"


def import_tool(
    kind: str, file: Path, *, origin_url: str, source_name: str, source_dir: str,
    tells_of_others: Callable[[str, str, Iterable[str]], Refusal | None] | None = None,
    code_sources: CodeSources = (),
) -> dict[str, Any]:
    """Validate the full export and store a unit only when its revision changes."""
    if not file.is_file():
        raise ValueError("the tool output must be a saved file")
    with file.open("rb") as handle:
        data = handle.read(MAX_TOOL_BYTES + 1)
    if len(data) > MAX_TOOL_BYTES:
        raise ValueError("the tool output exceeds the import size limit")
    raw = data.decode("utf-8")
    payload = read_tool_output(kind, raw.removeprefix("\ufeff"))
    place = urllib.parse.urlsplit(origin_url)
    if (not place.hostname or place.scheme not in ("http", "https") or place.username or place.password
            or not origin_url.isprintable() or any(char.isspace() for char in origin_url)):
        raise ValueError("the tool output needs a credential-free web origin_url")
    spec = _tool_spec(kind, payload, origin_url, code_sources)
    if kind in ("amplitude", "braze"):
        raw = ""
        digest = hashlib.sha256(f"{spec.title}\n{spec.body}\n{spec.keywords}".encode()).hexdigest()
    else:
        digest = hashlib.sha256(data).hexdigest()
    spec = replace(spec, connector=kind, reader="tool-import-1", title=" ".join(spec.title.split()),
                   origin_url=spec.origin_url or origin_url, version=" ".join(spec.version.split()) or digest)
    received = datetime.fromtimestamp(file.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
    text = _render(spec, raw, received)
    refuse(source_name, spec.unit_id, text)
    if raw:
        refuse(source_name, spec.unit_id, json.dumps(payload, ensure_ascii=False))
    if tells_of_others and (refusal := tells_of_others(source_name, spec.unit_id, (text,))):
        raise RefusedContent(refusal)
    base, name = Path(source_dir), f"{spec.unit_id}.unit.md"
    path = base / name
    refuse_link_out(base, path)
    result = {"unit_id": spec.unit_id, "version": spec.version, "origin_url": spec.origin_url}
    if (previous := _existing_revision(path, spec)) is not None:
        return {**result, "unit_id": previous.name.removesuffix(".unit.md"), "status": "unchanged", "writes": 0}
    write_unit(base, name, text)
    return {**result, "status": "written", "writes": 1}
