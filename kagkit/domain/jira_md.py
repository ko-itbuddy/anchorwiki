"""Pure Jira URL parser and Atlassian Document Format (ADF) to Markdown converter.

Only imports from `PURE_STDLIB` so it stays valid inside `kagkit/domain/`.
"""

from __future__ import annotations

import re
from typing import Any

JIRA_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*-\d+$")
_JIRA_BROWSE_URL_RE = re.compile(
    r"^(https?://([^/]+)(?:/[^?#]+)?)/browse/([A-Z][A-Z0-9_]*-\d+)(?:[?#].*)?$",
    re.IGNORECASE,
)
_URL_CREDS_RE = re.compile(r"https?://[^/\s:@]+:[^/\s@]+@")


def parse_jira_url(url_or_key: str, base_url: str = "") -> dict[str, Any]:
    """Parse a Jira browse URL (or bare `PROJ-123` when `base_url` is provided)."""
    raw = url_or_key.strip()
    if _URL_CREDS_RE.search(raw) or (base_url and _URL_CREDS_RE.search(base_url)):
        raise ValueError("credentials inside Jira URL are not allowed")

    m = _JIRA_BROWSE_URL_RE.match(raw)
    if m:
        prefix, host, key = m.group(1), m.group(2), m.group(3).upper()
        return {
            "ticket_key": key,
            "origin_url": f"{prefix}/browse/{key}",
            "host": host,
            "slug": f"jira-{key.lower()}",
        }

    up = raw.upper()
    if JIRA_KEY_RE.match(up):
        clean_base = base_url.strip().rstrip("/")
        if not clean_base.startswith(("https://", "http://")):
            raise ValueError(
                f"bare Jira key {up!r} requires JIRA_BASE_URL (http(s)://...) to construct origin_url"
            )
        host = clean_base.split("://", 1)[1].split("/", 1)[0]
        return {
            "ticket_key": up,
            "origin_url": f"{clean_base}/browse/{up}",
            "host": host,
            "slug": f"jira-{up.lower()}",
        }

    raise ValueError(f"not a valid Jira browse URL or ticket key: {url_or_key!r}")


def _render_inline_nodes(nodes: list[Any]) -> str:
    parts: list[str] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        ntype = str(node.get("type") or "")
        if ntype == "text":
            txt = str(node.get("text") or "")
            for mark in node.get("marks") or []:
                if not isinstance(mark, dict):
                    continue
                mtype = str(mark.get("type") or "")
                attrs = mark.get("attrs") or {}
                if mtype == "code":
                    txt = f"`{txt}`"
                elif mtype == "strong":
                    txt = f"**{txt}**"
                elif mtype == "em":
                    txt = f"*{txt}*"
                elif mtype == "link" and attrs.get("href"):
                    href = str(attrs["href"]).strip()
                    txt = f"[{txt}]({href})"
            parts.append(txt)
        elif ntype == "hardBreak":
            parts.append("\n")
        elif ntype == "inlineCard":
            url = str((node.get("attrs") or {}).get("url") or "").strip()
            if url:
                parts.append(url)
        elif ntype == "mention":
            txt = str((node.get("attrs") or {}).get("text") or "").strip()
            if txt:
                parts.append(txt)
    return "".join(parts)


def _render_block_node(node: dict[str, Any], indent: int = 0) -> list[str]:
    ntype = str(node.get("type") or "")
    content = node.get("content") or []
    attrs = node.get("attrs") or {}
    pad = " " * indent

    if ntype == "heading":
        level = max(1, min(6, int(attrs.get("level") or 2)))
        txt = _render_inline_nodes(content).strip()
        return [f"{'#' * level} {txt}"] if txt else []

    if ntype == "paragraph":
        txt = _render_inline_nodes(content).strip()
        return [f"{pad}{txt}"] if txt else []

    if ntype == "codeBlock":
        lang = str(attrs.get("language") or "").strip()
        code_txt = _render_inline_nodes(content).rstrip("\n")
        return [f"```{lang}\n{code_txt}\n```"]

    if ntype == "blockquote":
        inner: list[str] = []
        for child in content:
            if isinstance(child, dict):
                inner.extend(_render_block_node(child, 0))
        return [f"> {ln}" for ln in "\n".join(inner).splitlines() if ln.strip()]

    if ntype in ("bulletList", "orderedList"):
        lines: list[str] = []
        for idx, item in enumerate(content, start=1):
            if not isinstance(item, dict):
                continue
            prefix = "- " if ntype == "bulletList" else f"{idx}. "
            item_blocks: list[str] = []
            for child in item.get("content") or []:
                if isinstance(child, dict):
                    item_blocks.extend(_render_block_node(child, 0))
            if item_blocks:
                lines.append(f"{pad}{prefix}{item_blocks[0]}")
                for extra in item_blocks[1:]:
                    lines.append(f"{pad}  {extra}")
        return lines

    if ntype == "table":
        rows: list[str] = []
        for tr in content:
            if not isinstance(tr, dict):
                continue
            cells: list[str] = []
            for cell in tr.get("content") or []:
                if not isinstance(cell, dict):
                    continue
                cell_parts: list[str] = []
                for child in cell.get("content") or []:
                    if isinstance(child, dict):
                        cell_parts.extend(_render_block_node(child, 0))
                cells.append(" ".join(cell_parts).replace("|", "\\|").strip())
            if cells:
                rows.append("| " + " | ".join(cells) + " |")
        return rows

    out: list[str] = []
    for child in content:
        if isinstance(child, dict):
            out.extend(_render_block_node(child, indent))
    return out


def jira_adf_to_markdown(description: Any) -> str:
    """Convert Jira v3 ADF description JSON (or plain text) into clean Markdown."""
    if description is None:
        return ""
    if isinstance(description, str):
        return description.replace("\r\n", "\n").strip()
    if not isinstance(description, dict):
        return str(description).strip()
    blocks = _render_block_node(description)
    return "\n\n".join(b for b in blocks if b.strip()).strip()
