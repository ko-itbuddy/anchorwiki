"""Where a list of relations may be short: places that the map left open, and code files that it cannot read."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from kagkit.application.index_uc import INDEX
from kagkit.application.sources import own_sources, resolve_source
from kagkit.domain.code_files import counted, without_reader
from kagkit.domain.filters import Condition, Where
from kagkit.domain.model import Rows, SourceUnreachableError
from kagkit.domain.pack_schema import Pack
from kagkit.domain.redaction import mask_tree
from kagkit.domain.relations import IN, OPENED
from kagkit.domain.table_access import EITHER, READ, WRITE, WRITES, asks_for
from kagkit.domain.writer_rules import GAP, OPEN
from kagkit.ports.protocols import KnowledgeStore, VersionControl, WorkspaceFS

FROM_CODE = frozenset({READ, *WRITES, "requests", "calls"})  # what the map draws from code to another thing
# The name or the address is only known when the program runs, or the file was not read: it may be any.
_MAY_BE_ANY = frozenset({"table-dynamic", "base-unbound", "base-ambiguous", "url-dynamic", "path-not-literal", "parse-error"})
_NAMED = 3  # places that are written out


def _place(store: KnowledgeStore, gap: str) -> str:
    rows = store.evidence(f"node:{gap}")
    if not rows:
        return gap
    where = json.loads(rows[0]["locator_json"])
    line = where.get("line_start") or where.get("line")
    return f"{rows[0]['source']}:{where.get('path', '')}{f':{line}' if line else ''}"


def _open_places(store: KnowledgeStore, rel: str, node: str) -> list[str]:
    rels = tuple(asked for asked in (READ, WRITE, EITHER) if asks_for(asked, rel)) or (rel,)
    where = Where(types=(GAP,), conditions=(Condition("rel", "in", rels, (GAP,)), Condition("state", "=", (OPEN,), (GAP,))))
    found = store.matching(where)
    places = set()
    for gap in store.neighbours(sorted(found), depth=0)[0] if found else []:
        attrs = json.loads(gap.get("attrs_json") or "{}")
        candidates = json.loads(attrs.get("candidates") or "[]")
        if node in candidates or not candidates and attrs.get("reason") in _MAY_BE_ANY or attrs.get("kind") == "db":
            places.add(_place(store, str(gap["id"])))
    return sorted(places)


def code_not_read(rows: Rows, pack: Pack, vcs: VersionControl, fs: WorkspaceFS, kb_dir: str) -> dict[str, str]:
    """`source:path` -> language, of the code files in the newest state of each code source that no reader understands."""
    found: dict[str, str] = {}
    for raw in own_sources(rows.table("source")):
        kind = pack.evidence_kinds.get(str(raw["kind"]))
        if (kind.adapter if kind else raw["kind"]) != "code":
            continue
        src = resolve_source(raw, kb_dir, fs)
        try:
            files = vcs.list_files(src, vcs.head(src))
        except (OSError, RuntimeError, SourceUnreachableError):
            continue  # that it was not checked is said elsewhere
        found |= {f"{src.name}:{path}": language for path, language in without_reader(files).items()}
    return found


def add_open_ends(relations: Sequence[dict[str, Any]], store: KnowledgeStore, pack: Pack, not_read: Callable[[], Mapping[str, str]]) -> None:
    """Puts into each group that the map fills what may be missing from it. An open place that changes a table does not say how, so it
    may belong into every list of changes: it stands in the first of them."""
    if INDEX not in pack.node_types or GAP not in pack.node_types:
        return
    files: Mapping[str, str] | None = None
    for one in relations[:OPENED]:
        changes_told = False
        for group in one["groups"]:
            if group["direction"] != IN or group["rel"] not in FROM_CODE or group["rel"] in WRITES and changes_told:
                continue
            changes_told |= group["rel"] in WRITES
            if files is None:
                files = not_read()
            if places := _open_places(store, group["rel"], one["id"]):
                group["open"] = {"total": len(places), "places": places[:_NAMED]}
            if files:
                group["not_read"] = {"total": len(files), "languages": counted(files.values()), "places": list(files)[:_NAMED]}
            for key in ("open", "not_read"):
                if key in group:
                    group[key] = mask_tree(group[key])


__all__ = ["add_open_ends", "code_not_read"]
