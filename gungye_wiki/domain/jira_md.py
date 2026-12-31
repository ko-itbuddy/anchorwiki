"""Pure Jira URL parser and Atlassian Document Format (ADF) to Markdown converter.

Only imports from `PURE_STDLIB` so it stays valid inside `gungye_wiki/domain/`.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta
from itertools import groupby
from typing import Any
from urllib.parse import SplitResult, urlsplit

from gungye_wiki.domain.kinds import note
from gungye_wiki.domain.struck import strike

JIRA_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*-\d+$")


def _address(url: str) -> SplitResult:
    """The parts of an address. A message holds nothing of it: it may hold a login."""
    try:
        parts = urlsplit(url)
        parts.port  # no number: the address is cut at the wrong place, as by a `#` or `/` in a password
    except ValueError:
        raise ValueError("the Jira URL cannot be read") from None
    if parts.username is not None or parts.password is not None:
        raise ValueError("credentials inside Jira URL are not allowed")
    return parts


def parse_jira_url(url_or_key: str, base_url: str = "") -> dict[str, Any]:
    """Parse a Jira browse URL (or bare `PROJ-123` when `base_url` is provided)."""
    raw = url_or_key.strip()
    clean_base = base_url.strip().rstrip("/")
    parts, base = _address(raw), _address(clean_base)

    *before, page, last = ["", "", *parts.path.split("/")]
    key = last.upper()
    if parts.scheme in ("http", "https") and parts.hostname and page.lower() == "browse" and all(before[3:]) and JIRA_KEY_RE.match(key):
        return {
            "ticket_key": key,
            "origin_url": f"{parts.scheme}://{parts.netloc}{'/'.join(before[2:])}/browse/{key}",
            "host": parts.hostname or "",
            "slug": f"jira-{key.lower()}",
        }

    up = raw.upper()
    if JIRA_KEY_RE.match(up):
        if base.scheme not in ("http", "https"):
            raise ValueError(
                f"bare Jira key {up!r} requires JIRA_BASE_URL (http(s)://...) to construct origin_url"
            )
        if not base.hostname:
            raise ValueError("JIRA_BASE_URL needs a host")
        if base.query or base.fragment:
            raise ValueError("JIRA_BASE_URL can hold no '?' or '#'")
        return {
            "ticket_key": up,
            "origin_url": f"{clean_base}/browse/{up}",
            "host": base.hostname,
            "slug": f"jira-{up.lower()}",
        }

    raise ValueError("not a valid Jira browse URL or ticket key")


_INLINE = frozenset({"text", "hardBreak", "inlineCard", "mention", "emoji", "date", "status", "placeholder", "mediaInline", "inlineExtension"})
_CARDS = frozenset({"inlineCard", "blockCard", "embedCard"})
_MEDIA = frozenset({"media", "mediaInline"})
_ELSEWHERE = frozenset({"extension", "inlineExtension", "syncBlock"})
_HOLDERS = frozenset(
    "doc panel expand nestedExpand layoutSection layoutColumn mediaSingle mediaGroup caption bodiedExtension bodiedSyncBlock".split()
)


class _Reader:
    """Writes the nodes as Markdown. `away` counts what their text does not hold, `unknown` the kinds nobody named here."""

    def __init__(self) -> None:
        self.away: Counter[str] = Counter()
        self.unknown: Counter[str] = Counter()

    def inline(self, nodes: list[Any]) -> str:
        return "".join(self.one_inline(node) for node in nodes if isinstance(node, dict))

    def one_inline(self, node: dict[str, Any]) -> str:
        kind = str(node.get("type") or "")
        attrs = node.get("attrs") or {}
        if kind == "text":
            return self.marked(str(node.get("text") or ""), node.get("marks") or [])
        if kind == "hardBreak":
            return "\n"
        if kind in _CARDS:
            data = attrs.get("data") or {}
            parts = [attrs.get("url") or data.get("url"), data.get("name")]
            self.away["elsewhere"] += bool(attrs.get("datasource")) or not any(parts)  # a list that the service fills
            return " ".join(str(part).strip() for part in parts if part)
        if kind == "mention" and not attrs.get("text"):
            self.away["mention"] += 1
            return "@이름 모름"
        if kind == "emoji":
            return str(attrs.get("text") or attrs.get("shortName") or "")
        if kind == "date":
            return self.day(attrs.get("timestamp"))
        if kind in _MEDIA:
            shown = " ".join(str(attrs[key]).strip() for key in ("alt", "url") if attrs.get(key))
            return self.marked(shown, [mark for mark in node.get("marks") or [] if isinstance(mark, dict) and mark.get("type") == "link"])
        if kind in _ELSEWHERE:
            self.away["elsewhere"] += 1
        elif kind not in _INLINE and kind not in _HOLDERS:
            self.unknown[kind or "?"] += 1
        own = [str(attrs[key]).strip() for key in ("title", "text") if attrs.get(key)]
        return " ".join(filter(None, [*own, self.inline(node.get("content") or [])]))

    @staticmethod
    def day(timestamp: Any) -> str:
        """Milliseconds since 1970, as a text or a number."""
        try:
            return (datetime(1970, 1, 1) + timedelta(milliseconds=int(timestamp))).date().isoformat()
        except (TypeError, ValueError, OverflowError):
            return str(timestamp or "")

    @staticmethod
    def marked(text: str, marks: list[Any]) -> str:
        struck = False
        for mark in marks:
            if not isinstance(mark, dict):
                continue
            kind = str(mark.get("type") or "")
            href = str((mark.get("attrs") or {}).get("href") or "").strip()
            if kind == "code":
                text = f"`{text}`"
            elif kind == "strong":
                text = f"**{text}**"
            elif kind == "em":
                text = f"*{text}*"
            elif kind == "link" and href:
                about = str((mark.get("attrs") or {}).get("title") or "").strip()  # what shows while the mouse rests on it
                text = (f"[{text}]({href})" if text else href) + (f" ({about})" if about and about not in text else "")
            struck = struck or kind == "strike"
        return strike(text) if struck else text

    def blocks(self, nodes: list[Any], indent: int = 0) -> list[str]:
        """The nodes one under the other; inline nodes that stand among them make one line together."""
        out: list[str] = []
        for is_inline, group in groupby((n for n in nodes if isinstance(n, dict)), key=lambda n: n.get("type") in _INLINE):
            if is_inline:
                text = self.inline(list(group)).strip()
                out += [" " * indent + text] if text else []
            else:
                for node in group:
                    out += self.block(node, indent)
        return out

    def block(self, node: dict[str, Any], indent: int = 0) -> list[str]:
        kind = str(node.get("type") or "")
        content = node.get("content") or []
        attrs = node.get("attrs") or {}
        pad = " " * indent

        if kind == "heading":
            level = max(1, min(6, int(attrs.get("level") or 2)))
            text = " ".join(self.inline(content).split())
            return [f"{'#' * level} {text}"] if text else []
        if kind == "paragraph":
            text = self.inline(content).strip()
            return [f"{pad}{text}"] if text else []
        if kind == "codeBlock":
            code = self.inline(content).rstrip("\n")
            return [f"```{str(attrs.get('language') or '').strip()}\n{code}\n```"]
        if kind == "blockquote":
            return [f"> {line}" for line in "\n".join(self.blocks(content)).splitlines() if line.strip()]
        if kind in ("bulletList", "orderedList", "taskList", "decisionList"):
            return self.items(kind, node, pad)
        if kind == "table":
            return self.rows(content)
        if kind in _CARDS or kind in _MEDIA or kind in _ELSEWHERE:
            text = self.one_inline(node)
            return [f"{pad}{text}"] if text else []
        if kind == "rule":
            return []
        if kind not in _HOLDERS:
            self.unknown[kind or "?"] += 1
        self.away["elsewhere"] += kind == "bodiedExtension" and bool(attrs.get("parameters"))  # its app reads them, no person does
        own = [f"{pad}{str(attrs[key]).strip()}" for key in ("title", "text", "url") if attrs.get(key)]
        return own + self.blocks(content, indent)

    def items(self, kind: str, node: dict[str, Any], pad: str) -> list[str]:
        attrs = node.get("attrs") or {}
        first = attrs.get("order")
        number = first if isinstance(first, int) else 1
        lines: list[str] = []
        for item in node.get("content") or []:
            if not isinstance(item, dict):
                continue
            if item.get("type") == kind:  # a list of tasks stands beside the task it belongs to
                lines += self.items(kind, item, pad + "  ")
                continue
            mark = "- "
            if kind == "orderedList":
                mark, number = f"{number}. ", number + 1
            elif kind == "taskList":
                mark = f"- [{'x' if (item.get('attrs') or {}).get('state') == 'DONE' else ' '}] "
            parts = self.blocks(item.get("content") or [])
            if parts:
                lines.append(f"{pad}{mark}{parts[0]}")
                lines += [f"{pad}  {part}" for part in parts[1:]]
        return lines

    def rows(self, content: list[Any]) -> list[str]:
        rows: list[str] = []
        for row in content:
            if not isinstance(row, dict):
                continue
            if row.get("type") != "tableRow":
                rows += self.block(row)
                continue
            cells = [
                " ".join(" ".join(self.blocks(cell.get("content") or [])).replace("|", "\\|").split())
                for cell in row.get("content") or [] if isinstance(cell, dict)
            ]
            if cells:
                rows.append("| " + " | ".join(cells) + " |")
        return rows

    def left_out(self) -> list[str]:
        told = []
        if self.away["elsewhere"]:
            told.append(f"다른 곳의 내용을 보여 주는 칸 {self.away['elsewhere']}개")
        if self.away["mention"]:
            told.append(f"언급한 사람 이름 {self.away['mention']}개")
        if self.unknown:
            told.append(note(f"모르는 모양 {self.unknown.total()}개의 꾸밈", self.unknown, ", 글자는 남김"))
        return told


def jira_adf_to_markdown(description: Any, left_out: list[str] | None = None) -> str:
    """Convert Jira v3 ADF description JSON (or plain text) into Markdown.

    What the ticket shows and its description does not hold is added to `left_out`.
    """
    if description is None:
        return ""
    if isinstance(description, str):
        return description.replace("\r\n", "\n").strip()
    if not isinstance(description, dict):
        return str(description).strip()
    reader = _Reader()
    blocks = reader.blocks([description])
    if left_out is not None:
        left_out.extend(reader.left_out())
    return "\n\n".join(b for b in blocks if b.strip()).strip()
