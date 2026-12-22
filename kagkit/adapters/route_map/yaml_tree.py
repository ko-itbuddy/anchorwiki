"""The block-mapping subset of YAML that OpenAPI and Spring settings use (stdlib only).

Keeps keys, scalar values, flow lists, `- value` lists and line numbers. Anything else
under a key is skipped, so a caller sees a missing value rather than a wrong one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_KEY = re.compile(r"""^("[^"]*"|'[^']*'|[^\s'"#\-\[\{][^#]*?|-[^\s#][^#]*?)\s*:(?:\s+(.*))?$""")


@dataclass
class Entry:
    value: str = ""
    line: int = 0
    children: dict[str, Entry] = field(default_factory=dict)
    items: list[str] = field(default_factory=list)


def _scalar(text: str) -> str:
    text = text.strip()
    if text[:1] in ("'", '"'):
        end = text.find(text[0], 1)
        return text[1:end] if end > 0 else text[1:]
    return text.split(" #", 1)[0].strip()


def parse_yaml(text: str) -> list[Entry]:
    """One root per `---` document."""
    roots = [Entry()]
    stack: list[tuple[int, Entry]] = [(-1, roots[0])]
    block: int | None = None  # indent of a `key: |` whose body is being skipped
    for number, raw in enumerate(text.splitlines(), 1):
        body = raw.strip()
        if not body or body.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        if block is not None:
            if indent > block:
                continue
            block = None
        if raw.startswith("---"):
            roots.append(Entry())
            stack = [(-1, roots[-1])]
            continue
        if body == "-" or body.startswith("- "):
            while stack[-1][0] > indent:
                stack.pop()
            item = body[1:].strip()
            if item and not _KEY.match(item):
                stack[-1][1].items.append(_scalar(item))
            else:  # a list of mappings: its keys must not leak into the parent
                block = indent
            continue
        while stack[-1][0] >= indent:
            stack.pop()
        found = _KEY.match(body)
        if not found:
            continue
        key, value = found.group(1).strip("'\""), (found.group(2) or "").strip()
        if value.startswith("#"):
            value = ""
        entry = Entry(line=number)
        stack[-1][1].children[key] = entry
        if value[:1] in ("|", ">"):
            block = indent
        elif value.startswith("["):
            entry.items = [_scalar(v) for v in value.strip("[] ").split(",") if v.strip()]
        elif value:
            entry.value = _scalar(value)
        else:
            stack.append((indent, entry))
    return roots
