"""`link.py scan` and `link.py none`: stores the links that equal keys prove, and keeps the questions that are left on this machine.

The scan owns only what it wrote itself and nobody reviewed. What a person linked, removed or refuted, and every
link that a review names, is not touched. Such a link counts only after a review (`Link.waits`).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from gungye_wiki.application.gateway import apply_gateway_changes
from gungye_wiki.application.links_uc import Kept, name_here, with_place
from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.application.removal_uc import reason_problem
from gungye_wiki.domain.disclosure import PEER_ITEM, REFERS_TO, SAME_AS, STAND_IN
from gungye_wiki.domain.link_scan import OTHER_SITE, Gap, Keyed, key_of, matched
from gungye_wiki.domain.links import OTHER_SYSTEMS, Link, link_rows, links_of, older_copy, stand_in, two_systems, unfit, without_unused
from gungye_wiki.domain.model import Change, Rows, canonical_json, row_pk_tuple
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.peer_items import PeerReading
from gungye_wiki.domain.peers import PRIVATE, PUBLIC, Identity
from gungye_wiki.domain.refuted import refuted_rows
from gungye_wiki.domain.removal import LIVE, Deletions, take_out
from gungye_wiki.domain.row_time import as_text, times_of
from gungye_wiki.domain.shell_words import quoted
from gungye_wiki.ports.protocols import Clock, DumpCodec, RowChecker, WorkspaceFS
from gungye_wiki.ports.rows import Change as Unit, Look, Why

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


def _why_not(reading: PeerReading, me: Identity) -> str:
    """Asked before anything is compared: a KB that others may read learns nothing of a private one, not even by a question."""
    name = reading.peer.name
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


def _sites(gap: Gap) -> set[tuple[str, str, str]]:
    return {(gap.kind, m.site, t.site) for m in gap.mine for t in gap.theirs}


def _answered_sites(rows: Rows, name: str) -> set[tuple[str, str, str]]:
    return {(str(x.get("kind")), str(x.get("here")), str(x.get("there"))) for x in two_systems(rows, name)}


def _plan(rows: Rows, deletions: Deletions, reading: PeerReading, name: str, *, answered_too: bool = False) -> Scan:
    """`answered_too`: also the questions about two sites that a person has answered."""
    refuted, reviewed = refuted_rows(rows), {str(r["row_key"]) for r in rows.table("review")}
    links = [link for link in links_of(rows) if link.kb_id == reading.peer.id]
    own = {
        (x.node, x.item): x for x in links
        if x.waits and x.rel == SAME_AS and not x.mixed_up and not {x.row_key, f"node:{stand_in(x.kb, x.item)}"} & (reviewed | refuted)
    }
    decided = {(x.node, x.item) for x in links} - own.keys()
    said_same = {(x.node, x.item) for x in links if x.rel == SAME_AS and x.row_key not in refuted} - own.keys()

    two = set() if answered_too else _answered_sites(rows, name)

    def closed(mine: Keyed, theirs: Keyed) -> bool:
        there = stand_in(name, theirs.id)
        return (mine.id, theirs.id) in decided or any(
            deletions.state_of(key)[0] != LIVE for key in (f"edge:{mine.id}|{SAME_AS}|{there}", f"node:{there}"))

    def answered(gap: Gap) -> bool:
        if gap.why == OTHER_SITE and _sites(gap) <= two:
            return True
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


def scan_links(
    codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, reading: PeerReading, *, me: Identity, fs: WorkspaceFS, kb_dir: str,
    name: str = "", kept: Kept = Kept(), apply: bool = False,
) -> Scan:
    """Without `apply` nothing is written, neither rows nor the list of gaps."""
    if problem := _why_not(reading, me):
        return Scan(problem)
    if not apply:
        with codec.look(dump_dir) as seen:
            return _planned(seen, reading, name)[1]
    with codec.change(dump_dir) as unit:
        here, plan = _planned(unit, reading, name)
        if plan.error:
            return plan
        if (plan.added or plan.updated or plan.removed) and (problem := _store(unit, pack, check_rows, reading, here, kept, plan)):
            return Scan(problem)
        _keep_gaps(fs, kb_dir, reading, plan.gaps)
    return Scan(added=plan.added, updated=plan.updated, removed=plan.removed, gaps=plan.gaps, unfit=plan.unfit, older=plan.older, applied=True)


def _planned(unit: Look, reading: PeerReading, wanted: str) -> tuple[str, Scan]:
    """(the name of the other KB here, what a scan would do). Where there is no name, the error of the scan says why."""
    rows = unit.everything()
    here, problem = name_here(rows, reading, wanted, "")
    return here, Scan(problem) if problem else _plan(rows, unit.deletions(), reading, here)


def _store(unit: Unit, pack: Pack, check_rows: RowChecker, reading: PeerReading, here: str, kept: Kept, plan: Scan) -> str:
    """Write the links of the plan. Why nothing was written, or ""."""
    stored = unit.everything()
    made = _rows_of((*plan.added, *plan.updated), stored, reading, here, kept, by_tool=True)
    rows, done = apply_gateway_changes(stored, [Change("upsert", table, row) for (table, _), row in made.items()], pack, check_rows, by_tool=True)
    if not done.ok:
        return done.error
    rows = take_out(rows, [link.row_key for link in plan.removed])[0]
    rows = without_unused(rows, [tables for _, tables in unit.deletions().held()], [stand_in(x.kb, x.item) for x in plan.removed])[0]
    unit.become(rows, of=unit.mark())
    try:
        refused = unit.keep(Why(by_hand=set(made)))
    except ValueError as exc:
        return str(exc)
    return "; ".join(r.format() for r in refused)


def _seal(kb_id: str) -> str:
    return hashlib.sha256(f"gaps of {kb_id}".encode()).hexdigest()


def _rows_of(
    pairs: Collection[tuple[Keyed, Keyed]], rows: Rows, reading: PeerReading, name: str, kept: Kept, *, by_tool: bool,
) -> dict[tuple[str, tuple[Any, ...]], dict[str, Any]]:
    """The rows of these links. What the row of the other KB holds besides, by a person or a later version, stays."""
    made: dict[tuple[str, tuple[Any, ...]], dict[str, Any]] = {}
    for mine, theirs in pairs:
        for table, some in link_rows(mine.id, SAME_AS, reading, reading.items[theirs.id], name=name, by_tool=by_tool).items():
            made |= {(table, row_pk_tuple(table, row)): row for row in some}
    for (table, pk), row in made.items():
        if table == "source":
            before = json.loads(known["settings_json"]) if (known := rows.get("source", pk)) else {}
            row["settings_json"] = canonical_json({**with_place(before, kept), **json.loads(row["settings_json"])})
    return made


@dataclass(frozen=True)
class Answered:
    error: str = ""
    pairs: tuple[tuple[str, str], ...] = ()  # not the same thing
    sites: tuple[tuple[str, str, str], ...] = ()  # kind, site here, site there: not one system
    named: tuple[str, ...] = ()  # the row keys of `pairs`


@locks_dumps
def answer_none(
    codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, clock: Clock, reading: PeerReading, *, me: Identity, fs: WorkspaceFS, kb_dir: str,
    value: str, reason: str, ask_again: bool = False, name: str = "", kept: Kept = Kept(),
) -> Answered:
    """A person's "none of these" to the gap of the key `value`, so that no scan asks it again.

    Of items, each pair is stored as a removed link, so a new holder of the key makes a new question. Of two sites only
    that they are two systems is stored, once for all their keys. `ask_again` takes such an answer about sites back.
    """
    if problem := _why_not(reading, me):
        return Answered(problem)
    with codec.change(dump_dir) as unit:
        rows, known = unit.everything(), unit.deletions()
        here, problem = name_here(rows, reading, name, "")
        if problem := problem or ("" if ask_again else reason_problem(codec, rows, reason)):
            return Answered(problem)
        gaps = [g for g in _plan(rows, known, reading, here, answered_too=ask_again).gaps if g.value in (value, value.upper())]
        sites = {s for g in gaps if g.why == OTHER_SITE for s in _sites(g)}
        if ask_again:
            sites &= _answered_sites(rows, here)
        if not (sites if ask_again else gaps):
            what = "answer about two sites" if ask_again else "open gap"
            return Answered(f"there is no {what} for {value}; link.py scan {quoted(reading.peer.name)} shows the gaps")
        reviewed = {str(r["row_key"]) for r in rows.table("review")}

        def is_open(mine: Keyed, theirs: Keyed) -> bool:
            there = stand_in(here, theirs.id)
            row_key = f"edge:{mine.id}|{SAME_AS}|{there}"
            if rows.get("edge", (mine.id, REFERS_TO, there)) or known.state_of(row_key)[0] != LIVE:
                return False
            edge = rows.get("edge", (mine.id, SAME_AS, there))
            return edge is None or edge["origin"] == "extract" and edge["confidence"] != "confirmed" and row_key not in reviewed

        pairs = [] if ask_again else [(m, t) for g in gaps if g.why != OTHER_SITE for m in g.mine for t in g.theirs if is_open(m, t)]
        made = _rows_of(pairs or [(gaps[0].mine[0], gaps[0].theirs[0])], rows, reading, here, kept, by_tool=False)
        if not pairs:  # only the row of the other KB, which holds what is said of its sites
            made = {k: row for k, row in made.items() if k[0] == "source"}
        if sites:
            said = [x for x in two_systems(rows, here) if (x.get("kind"), x.get("here"), x.get("there")) not in sites]
            said += [] if ask_again else [{"kind": kind, "here": a, "there": b, "reason": reason} for kind, a, b in sorted(sites)]
            for (table, _), row in made.items():
                if table == "source":
                    row["settings_json"] = canonical_json({**json.loads(row["settings_json"]), OTHER_SYSTEMS: said})
        after, done = apply_gateway_changes(rows, [Change("upsert", table, row) for (table, _), row in made.items()], pack, check_rows, by_tool=True)
        if not done.ok:
            return Answered(done.error)
        if refused := codec.screen(after, rows, set(made))[1]:
            return Answered("; ".join(r.format() for r in refused))
        named = tuple(f"edge:{m.id}|{SAME_AS}|{stand_in(here, t.id)}" for m, t in pairs)
        try:
            deletions = None
            if named:
                times = {k: (t["created_at"], t["updated_at"]) for k, t in times_of(after, unit.times(named), named).items()}
                applied = [str(m["version"]) for m in after.table("schema_migration")]
                after, deletions = known.delete(after, named, as_text(clock.now()), reason, times, applied)
            unit.become(after, of=unit.mark())
            if refused := unit.keep(Why(by_hand={k for k in made if after.get(*k)}, deletions=deletions)):
                return Answered("; ".join(r.format() for r in refused))
        except ValueError as exc:
            return Answered(str(exc))
    with codec.look(dump_dir) as seen:
        left = _plan(seen.everything(), seen.deletions(), reading, here).gaps
    _keep_gaps(fs, kb_dir, reading, left)
    return Answered(pairs=tuple((m.id, t.id) for m, t in pairs), sites=tuple(sorted(sites)), named=named)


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
