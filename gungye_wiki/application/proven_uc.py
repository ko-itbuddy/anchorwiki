"""What the last full check proved and still holds, so that only the rest is checked again.

Evidence is grouped by the part of a source it is read from (one file, or the whole source
when the adapter names no parts). A group is taken over only when every piece of it was
"same" last time, its records are byte for byte what they were, and the adapter can show that
nothing a verdict depends on has changed. "Same" leaves a record as it is, so taking it over
does nothing that a check would not do. Everything else (moved, changed, gone, superseded,
not checkable) depends on more than the part itself and is always checked in full.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.domain.model import Source
from gungye_wiki.ports.protocols import EvidenceAdapter

Key = tuple[str, str, str, str]  # source, adapter, part, table: chunks are anchored again more often than evidence


@dataclass
class Group:
    digest: str = ""
    anchors: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class Proven:
    """`states` are the source states of that check, `parts` the digest and part state per group.

    `cut`: source -> its `cut_mark`, where cutting it into chunks again changed nothing."""

    states: dict[tuple[str, str], str]
    parts: dict[Key, tuple[str, str]]
    cut: dict[str, str] = field(default_factory=dict)


def key_of(adapter: EvidenceAdapter | None, name: str, table: str, record: dict[str, Any]) -> Key:
    part = ""
    if part_key := getattr(adapter, "part_key", ""):
        try:
            part = str(json.loads(str(record["locator_json"])).get(part_key) or "")
        except (ValueError, AttributeError):
            part = ""  # the check itself will say what is wrong with it
    return str(record["source"]), name, part, table


def group(keyed: Iterable[tuple[Key, dict[str, Any]]], source_rows: dict[str, dict[str, Any]]) -> dict[Key, Group]:
    hashes: dict[Key, Any] = {}
    groups: dict[Key, Group] = {}
    for key, record in keyed:
        if key not in groups:
            groups[key] = Group()
            hashes[key] = hashlib.sha256(json.dumps(source_rows.get(key[0]), sort_keys=True).encode("utf-8"))
        # Both are JSON on one line, so a line break cannot be part of them.
        hashes[key].update(f"\n{record['locator_json']}\n{record['anchor_json']}".encode("utf-8", "surrogatepass"))
        try:
            groups[key].anchors.append(dict(json.loads(str(record["anchor_json"]))))
        except (ValueError, TypeError):
            groups[key].anchors.append({})
    for key, found in groups.items():
        found.digest = hashes[key].hexdigest()
    return groups


def _part_states(
    adapter: EvidenceAdapter | None, src: Source, parts: dict[str, list[dict[str, Any]]], since: str | None
) -> dict[str, str]:
    """A value per part, from an adapter whose `is_current` reads one part (a file); a part it cannot vouch for is left out."""
    tell = getattr(adapter, "part_states", None)
    return tell(src, parts, since) if tell and parts else {}


def still_same(
    proven: Proven,
    groups: dict[Key, Group],
    sources: Mapping[str, Source],
    adapters: dict[str, EvidenceAdapter],
    states: Mapping[tuple[str, str], str | None],
) -> set[Key]:
    """The groups whose earlier "same" is certain to be the answer now, when the sources are in `states`."""
    kept: set[Key] = set()
    waiting: list[Key] = []
    open_parts: dict[tuple[str, str], dict[str, list[dict[str, Any]]]] = {}
    for key, found in groups.items():
        name, adapter, part, _ = key
        if name not in sources or key not in proven.parts or proven.parts[key][0] != found.digest:
            continue
        was = proven.states.get((name, adapter))
        now = states.get((name, adapter))
        if was is None or now is None:
            continue
        if now == was:
            kept.add(key)
        elif part and proven.parts[key][1]:
            open_parts.setdefault((name, adapter), {}).setdefault(part, []).extend(found.anchors)
            waiting.append(key)
    now_parts = {
        (name, adapter): _part_states(adapters.get(adapter), sources[name], parts, proven.states[(name, adapter)])
        for (name, adapter), parts in open_parts.items()
    }
    return kept | {key for key in waiting if now_parts[key[:2]].get(key[2]) == proven.parts[key][1]}


def note(
    same: dict[Key, Group],
    carried: dict[Key, tuple[str, str]],
    sources: dict[str, Source],
    adapters: dict[str, EvidenceAdapter],
) -> list[list[str]]:
    """The groups that are "same" now, as they are kept for the next search."""
    fresh: dict[tuple[str, str], dict[str, list[dict[str, Any]]]] = {}
    for key, found in same.items():
        if key[2] and key not in carried:
            fresh.setdefault(key[:2], {}).setdefault(key[2], []).extend(found.anchors)
    states = {at: _part_states(adapters.get(at[1]), sources[at[0]], parts, None) for at, parts in fresh.items()}
    return [
        [*key, found.digest, carried[key][1] if key in carried else states.get(key[:2], {}).get(key[2], "")]
        for key, found in same.items()
    ]


def read_note(meta: dict[str, Any] | None, rules: str) -> Proven | None:
    """`rules` names the pack and the program: under other rules nothing earlier counts."""
    try:
        if meta is None or meta["rules"] != rules:
            return None
        return Proven(
            {(str(n), str(a)): str(state) for n, a, state in meta["inputs"]},
            {(str(n), str(a), str(p), str(t)): (str(digest), str(state)) for n, a, p, t, digest, state in meta["same"]},
            {str(n): str(mark) for n, mark in meta["cut"].items()},
        )
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
