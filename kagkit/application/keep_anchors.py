"""Keep the anchor a citation has while the cited file is still the same.

An anchor names the commit it was made at. Every run that writes makes its anchors at the
latest commit, so without this a commit that touches one file would rewrite the evidence of all
files, and the history of the dumps would no longer show what really changed.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from kagkit.domain.model import Rows, Source, canonical_json, row_pk_tuple
from kagkit.ports.protocols import VersionControl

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
    the path named another file.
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

    result = written.copy()
    for table in _TABLES:
        rows, changed = [], False
        for row in written.table(table):
            at = _place(row)
            mine = own.get((table, row_pk_tuple(table, row)))
            first = [mine[1]] if at and mine and mine[0] == at[0] else []
            if at and at[0] in known and at[1] not in (first or known[at[0]]):
                kept = next((c for c in [*first, *sorted(known[at[0]])] if holds(at[0], c, at[1])), None)
                if kept:
                    anchor = {**json.loads(str(row["anchor_json"])), "commit": kept}
                    row, changed = {**row, "anchor_json": canonical_json(anchor)}, True
            rows.append(row)
        if changed:
            result.set_table(table, rows)
    return result
