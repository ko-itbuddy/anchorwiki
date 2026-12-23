"""The lines of `deleted_row` between the files and the rows: what a reader does not see, what a write does with it."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping
from pathlib import Path
from typing import Any

from kagkit.domain.model import DumpState, Rows
from kagkit.domain.removal import PURGED, Content, Deletions, Move, take_out
from kagkit.domain.row_hash import format_row_key, parse_row_key
from kagkit.domain.row_time import as_text, shown, times_of
from kagkit.domain.shell_words import in_powershell, quoted
from kagkit.ports.protocols import Clock

TABLE = "deleted_row"


def line_problem(line: dict[str, Any]) -> str:
    """Why nobody can read this deletion ("" = it can be read). Never repeats a value: it holds deleted text."""
    if isinstance(line["n"], bool) or not isinstance(line["n"], int) or line["n"] < 1:
        return "n is no count"
    try:
        if parse_row_key(line["row_key"])[0] not in ("node", "edge"):
            return "row_key names no node and no relation"
        for entries in Deletions([line]).entries.values():
            Rows(entries[0].content.rows)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        return "row_key, moves or content is not as a deletion writes it"
    return ""


def _nodes_of(table: dict[str, Any]) -> dict[str, str]:
    """Old node id -> new one, as one run of `migrate.py --ids` has written it down."""
    later = {str(old): str(new) for old, new in table.get("moved_paths", {}).items()}
    nodes = dict(later)
    for item in table.get("outcomes", ()):
        if item["table"] == "node" and item["outcome"] in ("mapped", "merged") and isinstance(item["to"], str):
            new = parse_row_key(item["to"])[1][0]
            nodes[str(item["key"][0])] = later.get(new, new)
    return {old: new for old, new in nodes.items() if old != new}


def _moves(kb_dir: Path, lines: Collection[dict[str, Any]]) -> list[Move]:
    """Every run, but the big files are only read for a line that has not seen them."""
    seen = [set(json.loads(line["moves"] or "[]")) for line in lines]
    moves = []
    for path in sorted(kb_dir.glob("id-migration-*.json")):
        if all(path.name in names for names in seen):
            moves.append(Move(path.name, {}))
            continue
        try:
            table = json.loads(path.read_text(encoding="utf-8"))
            moves.append(Move(path.name, _nodes_of(table), frozenset(table.get("after", ()))))
        except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
            raise ValueError(f"{path.name} cannot be read, and a deletion may need the ids it moved") from exc
    return moves


def without_deleted(base: Path, rows: Rows, lines: Iterable[dict[str, Any]]) -> tuple[Rows, dict[str, Any]]:
    """(rows that a reader may see, the fields of `DumpState` about the others)."""
    lines = list(lines)
    deletions = Deletions(lines, _moves(base.resolve().parent, lines))
    shown, beside = take_out(rows, deletions.keys())
    return shown, {"deletions": deletions, "beside": beside}


def moved_in(state: DumpState, clock: Clock, more: Mapping[str, Content] | None = None) -> Deletions:
    """The lines with what a merge has brought beside them. Beside a purge mark it goes for good.

    `more`: what a move of ids brings to a deleted key, as far as the files do not show it yet."""
    now, applied = as_text(clock.now()), [str(m["version"]) for m in state.rows.table("schema_migration")]
    deletions = state.deletions
    for beside in (state.beside, {k: c for k, c in (more or {}).items() if k not in state.beside or c.rows != state.beside[k].rows}):
        rows = Rows({t: [r for c in beside.values() for r in c.rows.get(t, ())] for t in state.rows.to_dict()})
        times = {key: (line["created_at"], line["updated_at"]) for key, line in times_of(rows, state.times).items()}
        deletions = deletions.move_in(beside, now, times, applied)
    return deletions


def not_deleted(rows: Rows, deletions: Deletions, by_hand: Collection[tuple[str, tuple[Any, ...]]]) -> Rows:
    """`rows` without what is or hangs on a deleted key: a tool draws it in vain, a person is told."""
    left, dropped = take_out(rows, deletions.keys())
    # Evidence and a review are written for the row whose key they begin with.
    written = {str(pk[0]) if table in ("evidence", "review") else format_row_key(table, pk) for table, pk in by_hand}
    for key, content in sorted(dropped.items()):
        if written.isdisjoint([*content.keys(), *(str(r["row_key"]) for t in ("evidence", "review") for r in content.rows.get(t, ()))]):
            continue
        if deletions.status(key) == PURGED:
            raise ValueError(f"{key} was deleted for good (delete.py --purge); nothing on it can be written")
        since = max(str(e.line["deleted_at"] or "") for e in deletions.entries[key])
        raise ValueError(f"{key} was deleted at {shown(since)}; bring it back first{in_powershell(key)}: uv run scripts/restore.py {quoted(key)}")
    return left
