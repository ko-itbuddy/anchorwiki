"""Keep the anchor a citation has while the cited file is still the same.

An anchor names the commit it was made at. Every run that writes makes its anchors at the
latest commit, so without this a commit that touches one file would rewrite the evidence of all
files, and the history of the dumps would no longer show what really changed.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from gungye_wiki.domain.model import Rows, Source, canonical_json, row_pk_tuple
from gungye_wiki.domain.read_from import branch_in, with_branch
from gungye_wiki.ports.protocols import VersionControl

_TABLES = ("evidence", "chunk")
_Place = tuple[str, str, str]  # source, path, content of the file


def _place(row: Mapping[str, Any]) -> tuple[_Place, str] | None:
    """The cited file with its content id, and the commit; None for a source without commits."""
    anchor = json.loads(str(row["anchor_json"]))
    path = json.loads(str(row["locator_json"])).get("path")
    if not (path and anchor.get("commit") and anchor.get("blob_sha")):
        return None
    return (str(row["source"]), str(path), str(anchor["blob_sha"])), str(anchor["commit"])


def keep_stored_anchors(
    stored: Rows, written: Rows, sources: Mapping[str, Source], vcs: VersionControl | None
) -> Rows:
    """`written` with the stored commit wherever the file has not changed since that commit.

    A commit that is known to be outside the history of the source is not kept, nor one at which
    the path named another file. An anchor with nothing to keep takes the commit that last
    changed the file: it depends on the file alone, so two people who read the same change at
    different times write the same line.
    """
    if vcs is None:
        return written
    own: dict[tuple[str, tuple[Any, ...]], tuple[_Place, str]] = {}
    known: dict[_Place, set[str]] = {}
    for table in _TABLES:
        for row in stored.table(table):
            if at := _place(row):
                own[table, row_pk_tuple(table, row)] = at
                known.setdefault(at[0], set()).add(at[1])

    def holds(place: _Place, commit: str, now: str) -> bool:
        """The path named this very file at the stored commit, and that commit is still history."""
        source, path, blob = place
        if source not in sources or vcs.ancestry(sources[source], commit) is False:
            return False
        try:
            same_file = vcs.resolve(sources[source], commit, path) == vcs.resolve(sources[source], now, path)
        except RuntimeError:  # two files are possible and the commit cannot be read
            return False
        return same_file and not vcs.is_misread(sources[source], commit, path, blob)

    def stays(place: _Place, commit: str, mine: tuple[_Place, str] | None) -> str | None:
        """The stored commit to use for this anchor, `commit` when it is stored already."""
        first = [mine[1]] if mine and mine[0] == place else []
        if commit in (first or known.get(place, [])):
            return commit
        return next((c for c in [*first, *sorted(known.get(place, ()))] if holds(place, c, commit)), None)

    chosen: dict[tuple[str, tuple[Any, ...]], str] = {}
    new: dict[tuple[str, str], dict[str, _Place]] = {}  # (source, commit) -> path -> file without a stored anchor
    for table in _TABLES:
        for row in written.table(table):
            if at := _place(row):
                key = (table, row_pk_tuple(table, row))
                if kept := stays(*at, own.get(key)):
                    chosen[key] = kept
                elif at[0][0] in sources:
                    new.setdefault((at[0][0], at[1]), {})[at[0][1]] = at[0]
    changed_at: dict[tuple[_Place, str], str] = {}
    for (source, now), places in new.items():
        for path, commit in vcs.last_changes(sources[source], now, {p: place[2] for p, place in places.items()}).items():
            if holds(places[path], commit, now):
                changed_at[places[path], now] = commit

    # Which branch evidence came from that did not say so stays open, unless it cites the very commit that is read now.
    silent = {
        (table, row_pk_tuple(table, row)) for table in _TABLES for row in stored.table(table)
        if own.get((table, row_pk_tuple(table, row))) and not branch_in(json.loads(str(row["anchor_json"])))}
    result = written.copy()
    for table in _TABLES:
        rows, changed = [], False
        for row in written.table(table):
            if at := _place(row):
                commit = chosen.get((table, row_pk_tuple(table, row))) or changed_at.get(at, at[1])
                if commit != at[1]:
                    anchor, key = {**json.loads(str(row["anchor_json"])), "commit": commit}, (table, row_pk_tuple(table, row))
                    if key in silent and own[key] == (at[0], commit):
                        anchor = with_branch(anchor, "")
                    row, changed = {**row, "anchor_json": canonical_json(anchor)}, True
            rows.append(row)
        if changed:
            result.set_table(table, rows)
    return result
