"""What may break when a thing is removed: the walk of domain/reach.py over the rows of a wiki, and how far that could look."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from gungye_wiki.application.index_uc import MAP_KINDS, USE_KIND, states_now
from gungye_wiki.application.look_uc import starts_of
from gungye_wiki.application.open_ends_uc import left_open
from gungye_wiki.application.relations_uc import edge_key, where_of, why_left_out
from gungye_wiki.domain.addresses import address_note, rests_on
from gungye_wiki.domain.model import MODEL, PERSON, REFUTED
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.reach import (
    BEHIND, CALLER, LIMIT, NEVER_READ, NO_READER, NOT_ASKED, OPEN_PLACE, READ_FAILED, UNRESOLVED, UNTIED, Link, Reach, Short, Thing, can_break, what_breaks,
)
from gungye_wiki.ports.protocols import VersionControl, WorkspaceFS

if TYPE_CHECKING:
    from gungye_wiki.application.view_uc import CheckedView


def breaks_of(
    view: CheckedView, pack: Pack, one: Mapping[str, Any], sources: Sequence[Mapping[str, Any]], vcs: VersionControl | None, fs: WorkspaceFS, kb_dir: str,
    limit: int = LIMIT,
) -> Reach | None:
    """`one`: `id` and `type` of what is removed. None: nothing of its type is linked by running code or data.
    `sources`: the registered ones of this wiki itself. `vcs`: None when no code can be looked at here."""
    if not can_break(pack, str(one["type"])):
        return None
    with getattr(view.full, "reading", nullcontext)():
        starts = [str(one["id"]), *starts_of(view, view.full, pack, one)]
        found = what_breaks(pack, starts, lambda ring: _near(view, ring), limit)
        code = [raw for raw in sources if pack.adapter_of(str(raw["kind"])) == "code"]
        tables = any(found.things[one].role in ("data", "column") for one in found.starts)
        short = (*found.short, *of_sources(view, pack, code, vcs, fs, kb_dir, tables=tables), *of_open_ends(view, pack, found.things))
        return replace(found, short=short, sources=len(code), places=_places(view, pack, found))


def _near(view: CheckedView, ring: Sequence[str]) -> tuple[list[Thing], list[Link]]:
    return marked(view, ring, *view.full.neighbours(list(ring)))


def marked(view: CheckedView, ring: Sequence[str], nodes: Iterable[Mapping[str, Any]], edges: Sequence[Mapping[str, Any]]) -> tuple[list[Thing], list[Link]]:
    """What the full view has around `ring`, so that a link whose original has changed is walked and marked; the current one says which links are that."""
    nodes = list(nodes)
    here = {edge_key(e) for e in view.current.edges_of(list(ring))}
    away = {edge_key(e): e for e in edges if edge_key(e) not in here}
    view.stale.read(row for one, e in away.items() for row in (one, f"node:{e['src']}", f"node:{e['dst']}"))
    view.refuted.read([*(edge_key(e) for e in edges), *(f"node:{n['id']}" for n in nodes)])  # a view may have been opened with them

    confirmed = [edge_key(e) for e in edges if e["confidence"] == "confirmed"]
    view.by_person.read(confirmed)
    # A model had nothing to check against what cites nothing: that counts as unconfirmed, as in `grade_badge`.
    bare = {row for row, proofs in view.full.evidence_of([row for row in confirmed if row not in view.by_person]).items() if not proofs} if confirmed else set()

    def link(edge: Mapping[str, Any]) -> Link:
        row, grade = edge_key(edge), str(edge["confidence"])
        by = "" if grade != "confirmed" else PERSON if row in view.by_person else MODEL
        return Link(str(edge["src"]), str(edge["rel"]), str(edge["dst"]), "heuristic" if row in bare else grade, why(edge), "" if row in bare else by,
                    address_note({"rests_on": rests_on(edge, view.addresses)}).strip())

    def why(edge: Mapping[str, Any]) -> str:
        if any(row in view.refuted for row in (edge_key(edge), f"node:{edge['src']}", f"node:{edge['dst']}")):
            return REFUTED
        return why_left_out(view, edge) if edge_key(edge) in away else ""

    return ([Thing(str(n["id"]), str(n["type"]), str(n["label"])) for n in nodes],
            [link(e) for e in edges])


def _said(reason: str, names: Collection[str], total: int = 0) -> list[Short]:
    return [Short(reason, total or len(names), tuple(names))] if names else []


def of_sources(
    view: CheckedView, pack: Pack, code: Sequence[Mapping[str, Any]], vcs: VersionControl | None, fs: WorkspaceFS, kb_dir: str, *, tables: bool,
) -> list[Short]:
    """`tables`: whether it matters who uses a table."""
    others = _said(NOT_ASKED, sorted({link.kb for link in view.links}))
    if vcs is None:
        return [*_said(READ_FAILED, sorted(str(raw["name"]) for raw in code)), *others]
    kinds = [kind for kind in MAP_KINDS if kind in pack.rels]
    if tables:
        kinds.append(USE_KIND)  # who reads and writes a table is read by a command of its own
    states = states_now(view.full, pack, code, vcs, fs, kb_dir)
    failed = {s.source for s in states if s.error or s.mixed}
    never = {s.source for s in states if s.without(kinds)} - failed
    return [
        *_said(NEVER_READ, sorted(never)),
        *_said(READ_FAILED, sorted(failed)),
        *_said(BEHIND, sorted(s.source for s in states if s.lag and s.source not in never | failed)),
        *_said(NO_READER, [f"{s.source}:{path}" for s in states for path in s.not_read]),
        *others,
    ]


def of_open_ends(view: CheckedView, pack: Pack, things: Mapping[str, Thing]) -> list[Short]:
    more = left_open(view.full, pack, things)
    return [*_said(OPEN_PLACE, more.places), *_said(CALLER, more.callers), *_said(UNTIED, more.untied), *_said(UNRESOLVED, sorted(more.unresolved), sum(more.unresolved.values()))]


def _places(view: CheckedView, pack: Pack, found: Reach) -> dict[str, str]:
    """Where each end and each link of a chain stands."""
    rows = dict.fromkeys(row for end in found.ends for row in (*(f"node:{one}" for one in (end.id, *end.circle)), *(link.row for link in end.chain)))
    return {row: where_of(pack, proofs[0]) for row, proofs in view.full.evidence_of(list(rows)).items() if proofs} if rows else {}


__all__ = ["breaks_of", "marked", "of_open_ends", "of_sources"]
