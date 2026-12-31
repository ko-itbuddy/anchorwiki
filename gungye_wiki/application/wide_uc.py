"""`query.py --global`: the places that a question about a whole subject touches, from a SELECT of the caller and the calculated groups.

The usual word search takes no part: with it the right files came up less often than without it.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, cast

from gungye_wiki.application.findings import read_ahead
from gungye_wiki.application.view_uc import CheckedView
from gungye_wiki.domain.alignment import content_words, expand
from gungye_wiki.domain.filters import FilterError, Where
from gungye_wiki.domain.grouping import GROUPS
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.redaction import mask_tree, mask_values
from gungye_wiki.domain.shown_groups import usable
from gungye_wiki.domain.themes import Place, Theme, across, find_themes, join_places
from gungye_wiki.domain.told import in_text
from gungye_wiki.ports.protocols import AsksInSql

SQL_ROWS = 100  # rows of the caller's SELECT that are taken in
_ROWS, _MEMBERS = 3, 5  # shown for each place and for each theme


@dataclass(frozen=True)
class Wide:
    places: tuple[Place, ...]  # one page of them
    total: int
    themes: tuple[Theme, ...]
    heads: Mapping[str, Mapping[str, Any]]  # group -> what `shown_groups` says of it
    rows: Mapping[str, Mapping[str, Any]]
    at: Mapping[str, str]  # id -> where its evidence stands
    status: Mapping[str, str]
    selected: int | None  # rows of the SELECT that are shown rows of this KB; None: none was given, or it did not run
    notes: tuple[str, ...] = ()  # which of the two ways took no part, and why


def search_wide(
    view: CheckedView, pack: Pack, grouper: str, question: str, words: Sequence[str], sql: str | None, *, include_stale: bool, limit: int,
    where: Where = Where(),
) -> Wide:
    """`sql`: a SELECT of the caller whose first column holds node ids, best first. `words`: of the subject; without them
    those of the question.

    Each way stands in for the other: a SELECT that does not run leaves the groups, groups that cannot be used leave the
    SELECT, and a note says so. Fails with `FilterError` when neither is left, or when what is left finds nothing: that
    would read as if the KB had nothing."""
    if where.impossible:
        return Wide((), 0, (), {}, {}, {}, {}, 0 if sql is not None else None, ())
    notes: list[str] = []
    groups = None
    try:
        groups = usable(view.groups, grouper, include_stale)
    except FilterError as exc:
        if sql is None:
            raise
        notes.append(f"only your SELECT was used: {exc}")
    store = view.full if include_stale else view.current
    rows = store.load_all()
    nodes = {str(n["id"]): n for n in rows.table("node")}
    kinds = pack.rels[GROUPS].dst if GROUPS in pack.rels else ()  # a pack need not have groups; the SELECT stands alone
    allowed: set[str] | None = None
    if where:
        allowed = set() if where.impossible else store.matching(where)
    read_ahead(view.refuted, (f"node:{i}" for i, n in nodes.items() if n["type"] in kinds and (allowed is None or i in allowed)))
    may = {i: n for i, n in nodes.items() if n["type"] in kinds and f"node:{i}" not in view.refuted and (allowed is None or i in allowed)}
    if not words:
        found = expand(question, rows, None)
        words = [*content_words(question), *found.added]
    themes = find_themes(may, groups.members, words) if groups else []
    selected: list[str] | None = None
    if sql is not None:
        try:
            found_ids = cast(AsksInSql, store).select_ids(sql, min(SQL_ROWS, pack.max_rows))
        except ValueError as exc:
            why = f"--global-sql did not run: {in_text(mask_values(str(exc), code=True))}"
            if groups is None:
                raise FilterError(f"{why}; and {notes[0].partition(': ')[2]}") from exc
            notes.append(f"only calculated groups were used: {why}")
        else:
            read_ahead(view.refuted, (f"node:{i}" for i in found_ids if i in nodes))
            selected = [i for i in dict.fromkeys(found_ids) if i in nodes and f"node:{i}" not in view.refuted and (allowed is None or i in allowed)]
    places = join_places(selected or [], across(themes))
    if notes and not places:
        raise FilterError(f"nothing found, and {notes[0]}")
    shown = places[:limit]
    ids = {i for p in shown for i in p.rows[:_ROWS]} | {i for t in themes for i in t.members[:_MEMBERS]}
    read_ahead(view.stale, (f"node:{i}" for i in ids))
    status = {i: view.stale[f"node:{i}"][0]["status"] for i in ids if f"node:{i}" in view.stale}
    return _hidden(Wide(tuple(shown), len(places), tuple(themes), {t.group: groups.head(t.group) for t in themes} if groups else {}, {i: nodes[i] for i in ids if i in nodes}, _places_of(rows.table("evidence"), ids), status, None if selected is None else len(selected), tuple(notes)))


def _hidden(found: Wide) -> Wide:
    """What is shown, with every key-like value masked as the usual search masks it. Finding, joining and order are done."""
    ids = {i for p in found.places for i in p.rows} | {i for t in found.themes for i in t.members} | set(found.rows) | set(found.at) | set(found.status)
    new = {i: mask_tree(i) for i in ids}
    groups = {g: mask_tree(g) for g in {t.group for t in found.themes} | set(found.heads)}
    return replace(
        found,
        places=tuple(replace(p, name=mask_tree(p.name), rows=tuple(new[i] for i in p.rows)) for p in found.places),
        themes=tuple(replace(t, group=groups[t.group], words=mask_tree(t.words), members=tuple(new[i] for i in t.members)) for t in found.themes),
        heads={groups[g]: mask_tree(dict(h)) for g, h in found.heads.items()},
        rows={new[i]: mask_tree(dict(n)) for i, n in found.rows.items()},
        at={new[i]: mask_tree(a) for i, a in found.at.items()},
        status={new[i]: s for i, s in found.status.items()},
        notes=mask_tree(found.notes),
    )


def _places_of(evidence: Sequence[Mapping[str, Any]], ids: Collection[str]) -> dict[str, str]:
    at: dict[str, str] = {}
    for one in evidence:
        node_id = str(one["row_key"]).removeprefix("node:")
        if node_id in ids and str(one["row_key"]).startswith("node:"):
            place = json.loads(one["locator_json"])
            where = place.get("path") or place.get("doc_id") or ""
            if where:
                at.setdefault(node_id, f"{one['source']}:{where}" + (f":{place['line']}" if place.get("line") else ""))
    return at


def wide_text(found: Wide) -> str:
    def row(node_id: str) -> str:
        n = found.rows[node_id]
        old = f" [{found.status[node_id]}]" if node_id in found.status else ""
        return f"[{n['confidence']}]{old} {in_text(node_id)}" + (f" ({in_text(found.at[node_id])})" if node_id in found.at else "")

    by = " and ".join([f"your SELECT ({found.selected} row(s) of this KB)"] * (found.selected is not None) + ["calculated groups"] * (found.selected is None or not found.notes))
    lines = [f"[note] {note}" for note in found.notes]
    lines += [f"[places] {len(found.places)} of {found.total} place(s), found by {by}; ask for one by its id before you cite it"]
    for n, place in enumerate(found.places, 1):
        how = "sql and group" if place.sql and place.wide else "sql" if place.sql else "group"
        lines.append(f"{n}. {in_text(place.name)} ({how})")
        lines += [f"   - {row(i)}" for i in place.rows[:_ROWS]]
    lines.append(f"[themes] calculated groups, not evidence: {len(found.themes)}")
    for theme in found.themes:
        head = found.heads[theme.group]
        lines.append(f"  - {in_text(head['label'])}, {head['size']} member(s){'' if head['current'] else ' [old]'}; words: {in_text(', '.join(theme.words[:_MEMBERS]))}")
        lines.append(f"    {', '.join(in_text(m) for m in theme.members[:_MEMBERS])}")
    lines.append("RESULT: " + ("places found" if found.places else "nothing found"))
    return "\n".join(" ".join(line.splitlines()) if not line.startswith(" ") else line for line in lines)
