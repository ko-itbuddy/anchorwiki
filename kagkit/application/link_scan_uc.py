"""`link.py scan`: stores the links that equal keys prove, and keeps the questions that are left on this machine.

The scan owns only what it wrote itself and nobody reviewed. What a person linked, removed or refuted, and every
link that a review names, is not touched. Such a link counts only after a review (`Link.waits`).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection
from dataclasses import dataclass

from kagkit.application.gateway import apply_gateway_changes
from kagkit.application.links_uc import Kept, name_here, with_place
from kagkit.application.locking import locks_dumps
from kagkit.domain.disclosure import PEER_ITEM, SAME_AS, STAND_IN
from kagkit.domain.link_scan import Gap, Keyed, key_of, matched
from kagkit.domain.links import Link, link_rows, links_of, older_copy, stand_in, unfit, without_unused
from kagkit.domain.model import Change, DumpState, Rows, canonical_json, row_pk_tuple, way_to_times
from kagkit.domain.pack_schema import Pack
from kagkit.domain.peer_items import PeerReading
from kagkit.domain.peers import PRIVATE, PUBLIC, Identity
from kagkit.domain.refuted import refuted_rows
from kagkit.domain.removal import LIVE, take_out
from kagkit.ports.protocols import DumpCodec, WorkspaceFS

GAPS_REL = ".state/link-gaps.json"
_FORMAT = 2


@dataclass(frozen=True)
class Scan:
    error: str = ""
    added: tuple[tuple[Keyed, Keyed], ...] = ()
    updated: tuple[tuple[Keyed, Keyed], ...] = ()
    removed: tuple[Link, ...] = ()
    gaps: tuple[Gap, ...] = ()
    unfit: int = 0  # items there that hold a key and have an id that cannot be linked
    older: int = 0  # own links left alone, since the copy here is older than the one they were made from
    applied: bool = False


def _why_not(codec: DumpCodec, reading: PeerReading, me: Identity, stored_as: str) -> str:
    """Asked before anything is compared: a KB that others may read learns nothing of a private one, not even by a question."""
    name = reading.peer.name
    if "row_time" not in codec.tables:
        return f"this KB has an older format that cannot hold links; {way_to_times(stored_as)}"
    if reading.peer.id == me.id:
        return f"{name} is this KB itself"
    if reading.peer.problem:
        return f"{name} was not read: {reading.peer.problem}"
    if not reading.peer.listed:
        return f"{name} is not on your list"
    if me.visibility != PRIVATE and reading.peer.visibility != PUBLIC:
        return f"{name} does not state that it is public, and this KB does not state that it is private, so nothing of it is said here"
    return "" if reading.whole else f"the files of {name} do not fit together, or it holds no item: nothing was compared"


def _my_keys(rows: Rows, refuted: Collection[str]) -> list[Keyed]:
    nodes = (n for n in rows.table("node") if n["type"] != PEER_ITEM and f"node:{n['id']}" not in refuted)
    return [k for n in nodes if not str(n["id"]).startswith(STAND_IN) and (k := key_of(str(n["id"]), str(n["type"]), str(n["attrs_json"] or "")))]


def _plan(state: DumpState, reading: PeerReading, name: str) -> Scan:
    rows = state.rows
    refuted, reviewed = refuted_rows(rows), {str(r["row_key"]) for r in rows.table("review")}
    links = [link for link in links_of(rows) if link.kb_id == reading.peer.id]
    own = {
        (x.node, x.item): x for x in links
        if x.waits and x.rel == SAME_AS and not x.mixed_up and not {x.row_key, f"node:{stand_in(x.kb, x.item)}"} & (reviewed | refuted)
    }
    decided = {(x.node, x.item) for x in links} - own.keys()
    said_same = {(x.node, x.item) for x in links if x.rel == SAME_AS and x.row_key not in refuted} - own.keys()

    def closed(mine: Keyed, theirs: Keyed) -> bool:
        there = stand_in(name, theirs.id)
        return (mine.id, theirs.id) in decided or any(
            state.deletions.state_of(key)[0] != LIVE for key in (f"edge:{mine.id}|{SAME_AS}|{there}", f"node:{there}"))

    def answered(gap: Gap) -> bool:
        pairs = [(m, t) for m in gap.mine for t in gap.theirs]
        return gap.keys == 1 and (any((m.id, t.id) in said_same for m, t in pairs) or all(closed(m, t) for m, t in pairs))

    theirs = [k for i in reading.items.values() if not i.refuted and (k := key_of(i.id, i.type, i.attrs_json))]
    found = matched(_my_keys(rows, refuted), [k for k in theirs if not unfit(k.id)])
    pairs = {(m.id, t.id): (m, t) for m, t in found.pairs if not closed(m, t)}
    newer_here = {pair for pair, link in own.items() if older_copy(link, reading)}
    return Scan(
        added=tuple(both for pair, both in pairs.items() if pair not in own),
        updated=tuple(both for pair, both in pairs.items()
                      if pair in own and pair not in newer_here and own[pair].sha256 != reading.items[pair[1]].sha256),
        removed=tuple(link for pair, link in own.items() if pair not in pairs and pair not in newer_here),
        gaps=tuple(gap for gap in found.gaps if not answered(gap)),
        unfit=sum(1 for k in theirs if unfit(k.id)),
        older=len(newer_here),
    )


@locks_dumps
def scan_links(
    codec: DumpCodec, dump_dir: str, pack: Pack, reading: PeerReading, *, me: Identity, fs: WorkspaceFS, kb_dir: str,
    name: str = "", kept: Kept = Kept(), stored_as: str = "", apply: bool = False,
) -> Scan:
    """Without `apply` nothing is written, neither rows nor the list of gaps."""
    if problem := _why_not(codec, reading, me, stored_as):
        return Scan(problem)
    state = codec.load(dump_dir)
    here, problem = name_here(state.rows, reading, name, "")
    if problem:
        return Scan(problem)
    plan = _plan(state, reading, here)
    if not apply:
        return plan
    if plan.added or plan.updated or plan.removed:
        rows, made = state.rows, {}
        for mine, theirs in (*plan.added, *plan.updated):
            for table, some in link_rows(mine.id, SAME_AS, reading, reading.items[theirs.id], name=here, by_tool=True).items():
                made |= {(table, row_pk_tuple(table, row)): row for row in some}
        for (table, pk), row in made.items():
            if table == "source":
                before = json.loads(known["settings_json"]) if (known := rows.get("source", pk)) else {}
                row["settings_json"] = canonical_json({**with_place(before, kept), **json.loads(row["settings_json"])})
        rows, done = apply_gateway_changes(rows, [Change("upsert", table, row) for (table, _), row in made.items()], pack, by_tool=True)
        if not done.ok:
            return Scan(done.error)
        rows = take_out(rows, [link.row_key for link in plan.removed])[0]
        rows = without_unused(rows, [tables for _, tables in state.deletions.held()], [stand_in(x.kb, x.item) for x in plan.removed])[0]
        try:
            refused = codec.write(dump_dir, rows, set(made))
        except ValueError as exc:
            return Scan(str(exc))
        if refused:
            return Scan("; ".join(r.format() for r in refused))
    _keep_gaps(fs, kb_dir, reading, plan.gaps)
    return Scan(added=plan.added, updated=plan.updated, removed=plan.removed, gaps=plan.gaps, unfit=plan.unfit, older=plan.older, applied=True)


def _seal(kb_id: str) -> str:
    return hashlib.sha256(f"gaps of {kb_id}".encode()).hexdigest()


def _keep_gaps(fs: WorkspaceFS, kb_dir: str, reading: PeerReading, gaps: Collection[Gap]) -> None:
    """How many there are, on this machine only. No word of the other KB: this one may become public, and its folder be copied."""
    kbs = _kept_gaps(fs, kb_dir) | {_seal(reading.peer.id): len(gaps)}
    fs.mkdir(fs.join_path(kb_dir, ".state"))
    fs.replace_text(fs.join_path(kb_dir, GAPS_REL), canonical_json({"format": _FORMAT, "kbs": kbs}) + "\n")


def _kept_gaps(fs: WorkspaceFS, kb_dir: str) -> dict[str, int]:
    """Nothing when the file is missing, broken or of another format: the next scan makes it again."""
    try:
        data = json.loads(fs.read_text(fs.join_path(kb_dir, GAPS_REL)))
        return {str(kb): int(number) for kb, number in data["kbs"].items()} if data["format"] == _FORMAT else {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def open_gaps(fs: WorkspaceFS, kb_dir: str, kb_ids: Collection[str]) -> dict[str, int]:
    """How many questions the last scan of each of these KBs left: its id -> their number."""
    kept = _kept_gaps(fs, kb_dir)
    return {kb_id: number for kb_id in kb_ids if (number := kept.get(_seal(kb_id), 0))}
