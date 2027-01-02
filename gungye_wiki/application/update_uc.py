"""What an update of a KB has to read again, and what it leaves for a person or a model.

After a run one hash is kept for each source: of its content, its registration, the pack, this program,
and the rows the KB has from it. A source whose hash is still the same would give the same rows, so it is
not read again. Beside it is the commit that was read: when that one left the history, the commits the
rows cite may have left it too, and the source is read again. Rows that came another way (a merge, a fact
written by hand) change the hash too. The hashes are kept with the readings of the map, in the user's cache
folder and never in the KB: whoever sends a KB cannot say that a source needs no reading. A source of
which something failed gets none. Without a hash a source is read.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from typing import Any

from gungye_wiki.application.check_uc import C3, C4, C6, C7, C8, C9, C10, CheckResult
from gungye_wiki.application.db_kb_uc import ddl_setting
from gungye_wiki.application.index_uc import INDEX, SourceStatus, index_inputs
from gungye_wiki.application.review_uc import count_review_items
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.checks import STORE_LACKS_TEXTS
from gungye_wiki.domain.model import TABLE_ORDER, TOOL_CHECKED, Rows, SourceUnreachableError, canonical_json
from gungye_wiki.domain.node_id import new_id
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.path_pattern import path_matches
from gungye_wiki.domain.row_hash import FACT_TABLES, row_key_for_row
from gungye_wiki.domain.source_state import is_read
from gungye_wiki.domain.writer_rules import attrs_of
from gungye_wiki.ports.protocols import VersionControl, WorkspaceFS
from gungye_wiki.ports.record_history import RecordHistory
from gungye_wiki.ports.route_map import Readings

_STATES = "update"  # the name of the hashes among the readings; they belong to no source


def _digest(*parts: object) -> str:
    return hashlib.sha256(canonical_json(parts).encode("utf-8")).hexdigest()


def _content(
    raw: Mapping[str, Any], pack: Pack, vcs_by_kind: Mapping[str, VersionControl], fs: WorkspaceFS, kb_dir: str, before: str
) -> tuple[str, str]:
    """(what the source holds now, its commit or ""); reading it is not needed for a git source."""
    adapter = pack.adapter_of(str(raw["kind"]))
    if adapter == "web":
        folder = fs.join_path(kb_dir, "snapshots")
        return _digest([[path, fs.read_text(path)] for path in sorted(fs.list_files(folder, "*"))]), ""
    src = resolve_source(dict(raw), kb_dir, fs)
    vcs = vcs_by_kind.get(adapter) or vcs_by_kind["none"]
    head = vcs.head(src)
    if adapter != "code":
        return head, ""
    kept = not before or before == head or vcs.is_ancestor(src, before)
    return vcs.blob_sha(src, head, "") if kept else f"history without {before}", head


def _own_index(row: Mapping[str, Any]) -> dict[str, Any]:
    """Without the hashes of what the map read beside this source: they change with every other source."""
    attrs = attrs_of(dict(row))
    return {**row, "attrs_json": canonical_json({**attrs, "inputs": sorted(index_inputs(attrs))})}


def _stored(rows: Rows) -> dict[str, list[Any]]:
    """source -> every row of the KB that was drawn from it, with its evidence and reviews."""
    found: dict[str, list[Any]] = {str(s["name"]): [s] for s in own_sources(rows.table("source"))}
    of_key: dict[str, set[str]] = {}
    for name in found:
        of_key[f"node:{new_id(INDEX, name, '')}"] = {name}
    for ev in rows.table("evidence"):
        of_key.setdefault(str(ev["row_key"]), set()).add(str(ev["source"]))
    of_chunk = {}
    for chunk in rows.table("chunk"):
        of_chunk[chunk["chunk_id"]] = str(chunk["source"])
        found.setdefault(str(chunk["source"]), []).append(chunk)
    for table in ("node", "edge", "chunk_node", "evidence", "review"):
        for row in rows.table(table):
            key = str(row["row_key"]) if "row_key" in row else row_key_for_row(table, row)
            names = set(of_key.get(key, ()))
            if table == "chunk_node" and row["chunk_id"] in of_chunk:
                names.add(of_chunk[row["chunk_id"]])
            if row.get("type") == INDEX:
                row = _own_index(row)
            for name in names:
                found.setdefault(name, []).append(row)
    return found


def source_states(
    fs: WorkspaceFS, pack: Pack, rows: Rows, vcs_by_kind: Mapping[str, VersionControl], kb_dir: str, program: str,
    known: Mapping[str, tuple[str, str]], leave: Collection[str] = (), broken: dict[str, str] | None = None,
) -> dict[str, tuple[str, str]]:
    """source -> (hash, commit); a source is unchanged when its hash is the one in `known`.
    Sources in `leave` are not opened; one that cannot be read is put into `broken` with the reason."""
    stored = _stored(rows)
    settings = fs.join_path(kb_dir, "kb.toml")
    allowed = fs.read_kb_config(kb_dir).open_by_name if fs.exists(settings) else {}
    found = {}
    for raw in own_sources(rows.table("source")):
        name = str(raw["name"])
        if name in leave or not is_read(raw):
            continue
        try:
            content, commit = _content(raw, pack, vcs_by_kind, fs, kb_dir, known.get(name, ("", ""))[1])
        except (RuntimeError, OSError, ValueError) as exc:
            if broken is None:
                raise
            broken[name] = str(exc)
            continue
        said = sorted(canonical_json(row) for row in stored[name])
        if name in allowed:  # giving or taking back the permission changes what is read of it
            said.append("open_by_name")
        found[name] = (_digest(program, pack.raw_fingerprint, content, said), commit)
    return found


def load_states(readings: Readings | None) -> dict[str, tuple[str, str]]:
    data = readings.get("", _STATES, readings.program) if readings is not None else None
    try:
        return {str(name): (str(state), str(commit)) for name, (state, commit) in (data or {}).items()}
    except (ValueError, TypeError):
        return {}


def save_states(readings: Readings | None, states: Mapping[str, tuple[str, str]]) -> None:
    if readings is not None and load_states(readings) != states:
        readings.put("", _STATES, readings.program, {name: list(state) for name, state in states.items()})


def first_time(readings: Readings | None, what: str) -> bool:
    """Whether this computer was not told `what` of this KB before. Without a cache it is told each time."""
    if readings is None:
        return True
    if readings.get("", f"told {what}", "1") is not None:  # not by the version of the program: a new one says it no more
        return False
    readings.put("", f"told {what}", "1", {})
    return True


def map_reason(
    rows: Rows, pack: Pack, vcs: VersionControl, fs: WorkspaceFS, kb_dir: str, reads: Callable[[str], bool],
    leave: Collection[str] = (), reads_alone: Callable[[str], bool] = lambda path: False,
) -> str:
    """Why this KB has a map to draw; "" when it has none. The files of sources in `leave` are not listed.

    Python alone is no reason: `extract` reads it, and a map of it is drawn when someone asked for one.
    A file that `reads_alone` takes counts only where no rule of the pack for code takes a file of its source:
    `extract` then gets no fact from it. Where it does, a map is drawn when someone asked for one.
    """
    if INDEX not in pack.node_types or not pack.gap_reasons:
        return ""
    code_rules = [glob for rule in pack.extractors if rule.source_kind == "code" for glob in rule.globs]
    for raw in own_sources(rows.table("source")):
        kind = pack.evidence_kinds.get(str(raw["kind"]))
        if kind is None or kind.adapter != "code":
            continue
        src = resolve_source(raw, kb_dir, fs)
        index = rows.get("node", (new_id(INDEX, src.name, ""),))
        if index and attrs_of(index).get("methods"):
            return f"{src.name} has one"
        if ddl_setting(src) is not None:
            return f"{src.name} holds table definitions"
        if src.name in leave:
            continue
        files = vcs.list_files(src, vcs.head(src))
        extracted = any(path_matches(path, glob) for path in files for glob in code_rules)
        if any(reads(path) or not extracted and reads_alone(path) for path in files):
            return f"{src.name} holds code it reads"
    return ""


@dataclass(frozen=True)
class Left:
    open_gaps: int
    for_model: int
    unreviewed: int
    stale: int


def corrected_by_hand(rows: Rows) -> dict[str, list[dict[str, Any]]]:
    """The items that a hand wrote and that a tool reads from an original too, each with its evidence."""
    read = {r["node_id"] for r in rows.table("chunk_node") if r["origin"] == "extract"}
    laws = {n["id"] for n in rows.table("node") if n["type"] == "regulation"}  # read as a whole: only its articles have a passage
    read |= {
        e["src"] for e in rows.table("edge")
        if e["rel"] == "contains" and (e["origin"] == "extract" or e["src"] in laws and e["dst"] in read)}
    kept: dict[str, list[dict[str, Any]]] = {row_key_for_row("node", n): [] for n in rows.table("node") if n["origin"] != "extract" and n["id"] in read}
    for item in rows.table("evidence") if kept else ():
        if item["row_key"] in kept:
            kept[item["row_key"]].append(item)
    return kept


def what_is_left(rows: Rows, statuses: Collection[SourceStatus], for_model: int, stale: int, only_a_person: Collection[str] = ()) -> Left:
    gaps = sum(sum(s.open_gaps.values()) for s in statuses)
    return Left(gaps, for_model, count_review_items(rows, only_a_person), stale)


def why_unread(records: RecordHistory) -> str:
    """Why git does not tell the history of the KB; "" when it does, or when there is none yet."""
    try:
        if records.started():
            records.head()
    except (OSError, RuntimeError, SourceUnreachableError) as exc:
        return str(exc)
    return ""


def _had(records: RecordHistory, table: str, value: str = "") -> bool:
    """Whether the KB once held such a row; True when its history is cut off or cannot be read, and so cannot say."""
    try:
        if not records.started():
            return False
        _, whole = records.head()
        # A row that is gone now was added by some commit; what else the file holds is no row.
        return not whole or any(
            line.table == table and line.text.startswith("INSERT ") and (not value or f"'{value}'" in line.text)
            for change in records.changes() for line in change.added)
    except (OSError, RuntimeError, SourceUnreachableError):
        return True


def not_begun(rows: Rows, results: Collection[CheckResult], records: RecordHistory, timed: Collection[str] = ()) -> dict[str, str]:
    """Checks that fail only because this KB has not come that far yet -> the next step.

    Each check is judged by itself, whatever else fails. Where there was something once (evidence, a review that
    passed, a relation between concepts), now or in the git history of the KB, nothing to check is a loss
    and stays a failure. What is left of the KB is asked first, for it may lie in no repository: a graded or
    reviewed row had evidence, and `timed`, the keys with a stored time, may name a relation that is gone.
    """
    grades = {str(row["confidence"]) for table in FACT_TABLES for row in rows.table(table)}
    proven = bool(grades & {TOOL_CHECKED, "confirmed"} or rows.table("review"))
    empty = {r.name for r in results if not r.ok and r.empty}
    steps = {}
    if C4 in empty and any(rows.table(name) for name in TABLE_ORDER):  # the files of the wiki hold something, as after a clone
        steps[C4] = "this computer has not built its own database of this wiki yet: uv run scripts/build.py --kb <dir>"
    if any(r.name == C4 and r.detail == STORE_LACKS_TEXTS for r in results):
        steps[C4] = STORE_LACKS_TEXTS
    if empty & {C3, C6, C7, C8} and not (rows.table("evidence") or proven) and not _had(records, "evidence"):
        for name in (C3, C6, C7, C8):
            if name in empty:
                steps[name] = "no fact with evidence yet: uv run scripts/add_source.py names a source, then uv run scripts/update.py reads it"
    if C9 in empty and "confirmed" not in grades and not any(r["verdict"] == "pass" for r in rows.table("review")) and not _had(records, "review", "pass"):
        steps[C9] = "no row was reviewed and confirmed yet: uv run scripts/review.py next, then uv run scripts/promote.py"
    if C10 in empty and not rows.table("concept_rel") and not any(key.startswith("concept_rel:") for key in timed) and not _had(records, "concept_rel"):
        steps[C10] = "no relation between concepts was recorded yet: uv run scripts/record.py concept_rel"
    return steps
