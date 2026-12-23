"""Evidence as a person or an agent names it: a place in a source. Commit and hash are worked out here."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any

from kagkit.application.sources import own_sources, resolve_source
from kagkit.domain.model import Locator, Rows
from kagkit.domain.pack_schema import Pack
from kagkit.domain.proof import plain_path
from kagkit.ports.protocols import EvidenceAdapter, WorkspaceFS

_LINES = re.compile(r"(\d+)(?:-(\d+))?")
HOW = "<source>:<path>:<line> or <source>:<path>:<first>-<last> in code, <source>:<document>:<heading> in documents (#2 behind it: its second paragraph)"


def evidence_at(
    values: Iterable[str], rows: Rows, pack: Pack, fs: WorkspaceFS, kb_dir: str, adapters: Mapping[str, EvidenceAdapter]
) -> list[dict[str, Any]]:
    """The evidence rows for these values. Each is a place (see `HOW`), or JSON as it is stored; there the
    kind and the anchor may be left out. ValueError says what is wrong with one."""
    found: list[dict[str, Any]] = []
    for value in values:
        if value.lstrip()[:1] in ("[", "{"):
            parsed = json.loads(value)
            items = parsed if isinstance(parsed, list) else [parsed]
        else:
            items = [_place(value, rows, pack)]
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("each evidence item must be a JSON object")
            if missing := {"source", "locator_json"} - item.keys():
                raise ValueError(f"evidence missing column {min(missing)}")
            item = _one_spelling(item)
            found.append(item if {"kind", "anchor_json"} <= item.keys() else _anchored(item, rows, pack, fs, kb_dir, adapters))
    return found


def _one_spelling(item: dict[str, Any]) -> dict[str, Any]:
    where = item["locator_json"]
    where = where if isinstance(where, dict) else json.loads(where)
    if not isinstance(where, dict) or "path" not in where or (path := plain_path(str(where["path"]))) == where["path"]:
        return item
    return {**item, "locator_json": Locator("code", {**where, "path": path}).to_json()}


def _source(name: str, rows: Rows) -> dict[str, Any]:
    raw = rows.get("source", (name,))
    if raw is None:
        known = ", ".join(sorted(str(s["name"]) for s in own_sources(rows.table("source"))))
        raise ValueError(f"no source {name!r} is registered; there are: {known or 'none'}")
    return raw


def _adapter_of(kind: str, pack: Pack) -> str:
    spec = pack.evidence_kinds.get(kind)
    return spec.adapter if spec else kind


def _place(value: str, rows: Rows, pack: Pack) -> dict[str, Any]:
    source, _, rest = value.partition(":")
    path, _, where = rest.rpartition(":")
    if not (source and path and where):
        raise ValueError(f"{value!r} names no place; write {HOW}")
    adapter = _adapter_of(str(_source(source, rows)["kind"]), pack)
    if adapter == "doc":
        doc, _, heading = rest.partition(":")
        return {"source": source, "locator_json": _paragraph(source, doc, heading, rows)}
    lines = _LINES.fullmatch(where)
    if adapter != "code" or lines is None:
        raise ValueError(f"{value!r} names no place in a source of the kind {adapter!r}; write {HOW}")
    first, last = int(lines[1]), int(lines[2] or lines[1])
    if not 1 <= first <= last:
        raise ValueError(f"{value!r}: the lines go from {first} to {last}")
    return {"source": source, "locator_json": {"path": path, "line": first, "line_end": last}}


def _paragraph(source: str, doc: str, heading: str, rows: Rows) -> dict[str, Any]:
    """A heading may be given without those above it, when the document has only one of that name."""
    known = {
        str(where["section"]) for c in rows.table("chunk")
        if c["source"] == source and (where := json.loads(c["locator_json"])).get("doc_id") == doc and "section" in where}
    heading, number = heading.strip(), re.search(r"\s*#(\d+)\s*$", heading)
    if number and not any(s == heading or s.endswith(f" > {heading}") for s in known):  # else the heading itself ends like that
        heading = heading[: number.start()].strip()
    else:
        number = None
    fits = [s for s in sorted(known) if s.endswith(f" > {heading}")]
    if heading not in known and len(fits) > 1:
        raise ValueError(f"{doc} has more than one {heading!r}: {'; '.join(fits)}")
    return {"doc_id": doc, "section": fits[0] if heading not in known and fits else heading, "paragraph": int(number[1]) if number else 1}


def _anchored(
    item: dict[str, Any], rows: Rows, pack: Pack, fs: WorkspaceFS, kb_dir: str, adapters: Mapping[str, EvidenceAdapter]
) -> dict[str, Any]:
    raw = _source(str(item["source"]), rows)
    kind = str(item.get("kind") or raw["kind"])
    name = _adapter_of(kind, pack)
    where = item["locator_json"] if isinstance(item["locator_json"], dict) else json.loads(item["locator_json"])
    if name not in adapters:
        raise ValueError(f"evidence of the kind {kind!r} needs its anchor_json")
    place, src = Locator(name, where), resolve_source(raw, kb_dir, fs)
    try:
        anchor = item.get("anchor_json") or adapters[name].anchor(src, place).to_json()
        if name == "code" and "line" in where and not adapters[name].read(src, place, adapters[name].anchor(src, place)):
            raise ValueError("there is nothing in these lines")
    except (OSError, RuntimeError, KeyError, ValueError) as exc:
        raise ValueError(f"cannot cite {raw['name']}:{where.get('path') or where.get('doc_id') or where}: {exc}") from exc
    return {**item, "kind": kind, "locator_json": place.to_json(), "anchor_json": anchor}
