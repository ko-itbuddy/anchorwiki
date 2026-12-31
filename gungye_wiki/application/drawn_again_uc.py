"""Names a drawn row that looks like a deleted one whose file is gone: the file may have moved.

Only a person knows whether it did. So this decides nothing; `migrate.py --ids --resolve-path` takes the
deletion along once somebody has said so.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from gungye_wiki.domain.model import DumpState, Source
from gungye_wiki.domain.node_id import evidence_by_key, place_of
from gungye_wiki.domain.removal import PURGED, Row
from gungye_wiki.domain.row_hash import parse_row_key
from gungye_wiki.domain.shell_words import in_powershell, quoted
from gungye_wiki.ports.protocols import VersionControl

Files = Callable[[str], frozenset[str] | None]  # source -> its files now; None: they cannot be read


def files_now(sources: dict[str, Source], vcs: VersionControl | None) -> Files:
    """Asks each source once, and only when somebody wants to know."""
    known: dict[str, frozenset[str] | None] = {}

    def ask(name: str) -> frozenset[str] | None:
        if name not in known:
            try:
                src = sources.get(name)
                known[name] = frozenset(vcs.list_files(src, vcs.head(src))) if src and vcs else None
            except (RuntimeError, ValueError, OSError):
                known[name] = None
        return known[name]

    return ask


def _name(path: str, inside: str) -> str:
    return inside or path.rsplit("/", 1)[-1]


def _texts(evidence: list[Row]) -> set[str]:
    return {sha for e in evidence if (sha := str(json.loads(e["anchor_json"]).get("sha256") or ""))}


def drawn_again(state: DumpState, files: Files) -> list[str]:
    known = state.deletions
    away: dict[tuple[str, str, str], list[tuple[str, str]]] = {}
    for key in known.keys():
        table, pk = parse_row_key(key)
        if table == "node" and (place := place_of(pk[0])):
            kind, source, path, inside = place
            away.setdefault((kind, source, _name(path, inside)), []).append((key, path))
    if not away:
        return []
    found: list[str] = []
    evidence: dict[str, list[Row]] | None = None
    for node in state.rows.table("node"):
        place = place_of(str(node["id"]))
        if node["origin"] != "extract" or place is None:
            continue
        kind, source, path, inside = place
        for old, was in away.get((kind, source, _name(path, inside)), ()):
            present = files(source)
            if was == path or present is None or was in present:
                continue
            key = f"node:{node['id']}"
            if evidence is None:
                evidence = evidence_by_key(state.rows)
            purged = known.status(old) == PURGED  # its text is gone: only the name is left to compare
            before = {sha for e in known.entries[old] for sha in _texts([r for r in e.content.rows.get("evidence", ()) if r["row_key"] == old])}
            if not purged and not before & _texts(evidence.get(key, [])):
                continue
            keep = "" if purged else f"; to keep it: restore.py {quoted(old)}"
            moved = f"{source}:{was}={path}"
            found.append(
                f"{key} looks like {old}, which was deleted, and {was} is gone. Did the file move? "
                f"migrate.py --ids --resolve-path {quoted(moved)} --apply takes the deletion along; "
                f"or delete.py {quoted(key)}{keep}{in_powershell(moved, key, old)}")
    return sorted(found)
