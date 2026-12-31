"""Fill in what a KB does not say yet of where its code was read: the branch of old evidence, and the repository and branch of a source."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.application.source_address_uc import place_to_keep
from gungye_wiki.application.sources import own_sources
from gungye_wiki.domain.model import Rows, Source, canonical_json
from gungye_wiki.domain.peers import Identity
from gungye_wiki.domain.read_from import branch_in, with_branch
from gungye_wiki.domain.repository import REPOSITORY, repository_in
from gungye_wiki.ports.protocols import DumpCodec, VersionControl


@dataclass
class Filled:
    evidence: int = 0  # lines of evidence and of passages
    sources: list[str] = field(default_factory=list)
    kept_out: dict[str, str] = field(default_factory=dict)  # source -> why the address of its repository is not stored


def _branches(rows: Rows, sources: Mapping[str, Source], vcs: VersionControl) -> tuple[Rows, int]:
    """Only where the recorded commit is the very one that is read now from a known branch: of any other nobody knows it."""
    read = {}
    for name, src in sources.items():
        try:
            if branch := vcs.branch_read(src):
                read[name] = vcs.head(src), branch
        except (RuntimeError, OSError):  # the step that reads the source tells of it
            continue
    result, count = rows, 0
    for table in ("evidence", "chunk"):
        written, before = [], count
        for row in rows.table(table):
            commit, branch = read.get(str(row["source"]), ("", ""))
            if commit and commit in str(row["anchor_json"]):
                anchor = json.loads(str(row["anchor_json"]))
                # Without the hash of its text a review would count the branch.
                if anchor.get("commit") == commit and anchor.get("sha256") and not branch_in(anchor):
                    row, count = {**row, "anchor_json": canonical_json(with_branch(anchor, branch))}, count + 1
            written.append(row)
        if count > before:
            result = result.copy() if result is rows else result
            result.set_table(table, written)
    return result, count


@locks_dumps
def fill_read_from(
    codec: DumpCodec, dump_dir: str, me: Identity, code: Mapping[str, Source], vcs: VersionControl,
    at_origin: Mapping[str, str], repository_of: Callable[[Mapping[str, Any]], tuple[str, str | None] | None],
) -> Filled:
    """`code`: the code sources that can be read now. `at_origin`: source -> the branch of its origin that was read.
    `repository_of`: the address of a source's repository and its folder there; None when nobody can look.

    What is recorded already stays. Nothing is written when there is nothing to fill."""
    done = Filled()
    with codec.look(dump_dir) as unit:  # git is asked here: the change opens after it
        stored, mark = unit.everything(), unit.mark()
        rows, done.evidence = _branches(stored, code, vcs)
        changed = {}
        for raw in own_sources(rows.table("source")):
            name, row = str(raw["name"]), dict(raw)
            if not row["main_branch"] and name in at_origin:
                row["main_branch"] = at_origin[name]
            if not repository_in(row) and (found := repository_of(row)) and found[0]:
                place, why = place_to_keep(me, *found, {}, None)
                if place:
                    row["settings_json"] = canonical_json({**json.loads(str(row["settings_json"] or "{}")), REPOSITORY: place})
                else:
                    done.kept_out[name] = why
            if row != raw:
                changed[name] = row
        if changed:
            rows = rows.copy() if rows is stored else rows
            for row in changed.values():
                rows.upsert("source", row)
            done.sources = sorted(changed)
    if done.evidence or changed:
        with codec.change(dump_dir) as writing:
            writing.become(rows, of=mark)
            refused = writing.keep()
        if refused:
            raise ValueError("; ".join(r.format() for r in refused))
    return done
