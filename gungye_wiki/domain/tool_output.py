"""Validate saved tool responses before any part of them is stored."""

from __future__ import annotations

import json
from typing import Any

IMPORT_KINDS = ("figma", "jira", "confluence", "amplitude", "braze")
MAX_TOOL_BYTES = 20_000_000
_FLAGS = {"truncated", "istruncated", "outputtruncated", "cutoff"}


def object_of(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _load(text: str) -> Any:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError()
            result[key] = value
        return result

    def invalid(word: str) -> None:
        raise ValueError()

    try:
        return json.loads(text, object_pairs_hook=unique, parse_constant=invalid)
    except (ValueError, RecursionError):
        raise ValueError("tool output is malformed JSON") from None


def _word_char(char: str) -> bool:
    return char.isalnum() or char == "_"


def _cut(text: str) -> bool:
    if "\x00" in text:
        return True
    folded = text.casefold()
    start = folded.find("[")
    while start != -1:
        pos = start + 1
        while pos < len(folded) and folded[pos].isspace():
            pos += 1
        tail = pos
        if folded.startswith("truncated", pos):
            tail = pos + len("truncated")
        elif folded.startswith("cut", pos):
            off = pos + len("cut")
            while off < len(folded) and folded[off].isspace():
                off += 1
            if off > pos + len("cut") and folded.startswith("off", off):
                tail = off + len("off")
        if tail > pos:
            while tail < len(folded) and folded[tail].isspace():
                tail += 1
            if tail < len(folded) and folded[tail] == "]":
                return True
        start = folded.find("[", pos)
    start = folded.find("output ")
    while start != -1:
        if start == 0 or not _word_char(folded[start - 1]):
            for phrase in ("output truncated", "output was truncated"):
                end = start + len(phrase)
                if folded.startswith(phrase, start) and (end == len(folded) or not _word_char(folded[end])):
                    return True
        start = folded.find("output ", start + 1)
    return False


def _incomplete_offset(node: dict[str, Any]) -> bool:
    start = node.get("startAt", node.get("offset", 0))
    if not isinstance(start, int) or isinstance(start, bool) or start != 0:
        return True
    total = node.get("total")
    if not isinstance(total, int) or isinstance(total, bool) or total <= 0:
        return False
    count = next((len(node[key]) for key in ("issues", "values", "comments", "worklogs", "histories", "results", "items")
                  if isinstance(node.get(key), list)), None)
    if count is None:
        count = next((node[key] for key in ("maxResults", "limit", "size")
                      if isinstance(node.get(key), int) and not isinstance(node[key], bool)), None)
    if count is None:
        return any(key in node for key in ("startAt", "maxResults", "offset", "limit", "size"))
    return count < total


def _guard(value: Any, *, complete: bool = True) -> None:
    pending = [value]
    while pending:
        node = pending.pop()
        if isinstance(node, dict):
            if complete and _incomplete_offset(node):
                raise ValueError("the tool output is incomplete")
            for key, child in node.items():
                name = key.casefold().replace("_", "").replace("-", "")
                if name == "iserror" and child is True:
                    raise ValueError("the tool reported an error")
                if name in _FLAGS and child is True:
                    raise ValueError("the tool output is truncated")
                if complete and ((name == "islast" and child is False)
                                 or (name in {"hasmore", "incomplete", "partial"} and child is True)):
                    raise ValueError("the tool output is incomplete")
            pending.extend(node.values())
        elif isinstance(node, list):
            pending.extend(node)
        elif isinstance(node, str) and _cut(node):
            raise ValueError("the tool output is truncated or contains a NUL character")


def _text_object(text: str) -> Any:
    stripped = text.strip()
    lines = stripped.splitlines()
    if lines and lines[0].casefold() == "```json" and lines[-1] == "```":
        return _load("\n".join(lines[1:-1]))
    if stripped.startswith(("{", "[")):
        return _load(stripped)
    # Some clients export a document as a titled Markdown block.
    if lines and lines[0].startswith("# "):
        start, width = len(stripped), 0
        for separator in ("\n\n", "\r\n\n", "\n\r\n", "\r\n\r\n"):
            index = stripped.find(separator)
            if 0 <= index < start:
                start, width = index, len(separator)
        if width:
            header, body = stripped[:start], stripped[start + width:]
            fields = dict(line.split(": ", 1) for line in header.splitlines()[1:] if ": " in line)
            return {**fields, "title": lines[0][2:], "body": body, "_plain_text": True}
    raise ValueError("tool output has no structured response or titled document")


def _figma_context(text: str) -> bool:
    """The default design-context tool emits a React component with JSX."""
    doc = text.strip()
    if doc.startswith("```"):
        first, _, doc = doc.partition("\n")
        if first not in ("```tsx", "```jsx", "```typescript", "```javascript") or not doc.endswith("```"):
            return False
        doc = doc[:-3].rstrip()
    return "export default function " in doc and "return" in doc and "<" in doc and ">" in doc and doc.endswith(("}", "};"))


def tool_payload(value: Any, *, allow_list: bool = False, figma: bool = False, complete: bool = True) -> dict[str, Any]:
    """Unwrap JSON-RPC and MCP results, including JSON encoded in a text block."""
    _guard(value, complete=complete)
    while isinstance(value, dict):
        if "jsonrpc" in value:
            if "error" in value:
                raise ValueError("the tool reported a JSON-RPC error")
            value = value.get("result")
        elif "structuredContent" in value:
            value = value["structuredContent"]
        elif isinstance(value.get("content"), list) and any(
            isinstance(block, dict) and block.get("type") for block in value["content"]
        ):
            blocks = [b["text"] for b in value["content"] if object_of(b).get("type") == "text" and isinstance(b.get("text"), str)]
            if figma and blocks and _figma_context(blocks[0]):
                return {"design_context": blocks[0]}
            if len(blocks) != 1:
                raise ValueError("the tool response needs one structured object or one document text block")
            value = _text_object(blocks[0])
            _guard(value, complete=complete)
        else:
            return value
    if allow_list and isinstance(value, list):
        return {"results": value}
    raise ValueError("the tool response has no object")


def jira_payload(payload: dict[str, Any]) -> dict[str, Any]:
    issue = object_of(payload.get("issue")) or payload
    fields = object_of(issue.get("fields"))
    if not fields:
        fields = {key: value for key, value in issue.items() if key not in ("key", "id")}
    if payload.get("_plain_text"):
        fields = {**fields, "summary": payload["title"], "description": payload["body"]}
    return {**issue, "fields": fields}


def confluence_payload(payload: dict[str, Any]) -> dict[str, Any]:
    return object_of(payload.get("page")) or object_of(payload.get("content")) or payload


def confluence_body(page: dict[str, Any]) -> tuple[str, str] | None:
    body = page.get("body")
    if isinstance(body, str):
        return body, "markdown"
    parts = object_of(body)
    for name in ("storage", "view", "markdown"):
        value = object_of(parts.get(name)).get("value")
        if isinstance(value, str):
            return value, name
    value = parts.get("value")
    fmt = str(parts.get("representation") or parts.get("format") or page.get("content_format") or "")
    if isinstance(value, str) and fmt in ("", "html", "storage", "markdown"):
        return value, fmt or "html"
    return None


def _valid_adf(node: Any) -> bool:
    if not isinstance(node, dict) or node.get("type") != "doc" or not isinstance(node.get("content"), list):
        return False
    pending = [node]
    while pending:
        part = pending.pop()
        if not isinstance(part, dict) or not isinstance(part.get("type"), str) or not part["type"].strip():
            return False
        if part["type"] == "text" and not isinstance(part.get("text"), str):
            return False
        for key in ("content", "marks"):
            if key in part:
                if not isinstance(part[key], list):
                    return False
                pending.extend(part[key])
    return True


def read_tool_output(kind: str, raw: str) -> dict[str, Any]:
    """Require the service's own body or document, including for a text export."""
    _guard(raw)
    if kind == "figma" and _figma_context(raw):
        return {"design_context": raw}
    payload = tool_payload(_text_object(raw), figma=kind == "figma")
    if kind == "figma":
        node = object_of(payload.get("document"))
        nodes = object_of(payload.get("nodes"))
        if not node and len(nodes) == 1:
            node = object_of(object_of(next(iter(nodes.values()))).get("document"))
        whole = bool(node.get("id") and (node.get("type") or node.get("children"))) or (
            isinstance(payload.get("design_context"), str) and _figma_context(payload["design_context"])
        )
    elif kind == "jira":
        body = jira_payload(payload)["fields"].get("description")
        whole = (isinstance(body, str) and bool(body.strip())) or _valid_adf(body)
    elif kind == "confluence":
        part = confluence_body(confluence_payload(payload))
        whole = part is not None and bool(part[0].strip())
    elif kind in ("amplitude", "braze"):
        from gungye_wiki.domain.marketing_md import marketing_document

        marketing_document(kind, payload)
        return payload
    else:
        raise ValueError("this connector does not support saved tool output")
    if not whole:
        raise ValueError(f"the tool output has no complete {kind} body or document")
    return payload
