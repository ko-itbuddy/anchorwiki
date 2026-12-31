"""One thing is in a wiki once: what each source reads, which sources read the same, and taking one of them out."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from gungye_wiki.application.cut_files import globs_of
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.lesson_files import LESSONS
from gungye_wiki.domain.model import SourceUnreachableError
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.read_once import Places, Reading, takes
from gungye_wiki.domain.removal import take_out
from gungye_wiki.domain.row_hash import parse_row_key
from gungye_wiki.ports.protocols import DumpCodec, VersionControl, WorkspaceFS

Where = Callable[[str], tuple[Places, bool, Callable[[str], str]]]  # a folder or file -> its places, whether it is a file, and `Reading.one_name`


def reading(row: Mapping[str, Any], pack: Pack, fs: WorkspaceFS, kb_dir: str, vcs_of: Mapping[str, VersionControl], where: Where) -> Reading | None:
    """What the source of this row reads; None for one that reads no files of its own: another KB, or a file of lessons."""
    kind = str(row["kind"])
    spec = pack.evidence_kinds.get(kind)
    if spec is None or spec.adapter == "kb" or kind == LESSONS:
        return None
    src = resolve_source(row, kb_dir, fs)
    name, globs = src.name, globs_of(pack, src)
    if src.location.startswith(("http://", "https://")):
        address = (("url", (src.location.rstrip("/"),)),)
        return Reading(name, kind, src.location, address, globs, None)
    # The registered folder: `src` may be a copy of a commit, made while the clone has work that is not committed.
    places, one_file, one_name = where(fs.place_here(kb_dir, str(row["location"])))
    files: tuple[str, ...] | None = None
    vcs = vcs_of.get(spec.adapter)
    for one, pinned in ((vcs, spec.adapter == "code"), (vcs_of.get("doc"), False)):  # git may not be asked: the folder itself
        if one is None:
            break
        try:
            listed = one.list_files(src, one.head(src) if pinned else None)
        except (Exception, SourceUnreachableError):  # noqa: BLE001 - compared by the folder alone when neither way lists it
            continue
        files = tuple(path for path in listed if takes(path, globs))
        break
    return Reading(name, kind, src.location, places, globs, files, one_file, one_name)


@dataclass(frozen=True)
class TakenOut:
    ok: bool
    error: str = ""
    chunks: int = 0
    rows: tuple[str, ...] = ()  # the items and relations that rest on nothing else
    lost_evidence: int = 0  # pieces of evidence of rows that stay
    held: tuple[str, ...] = ()  # rows that a person or an AI wrote or looked at, and that rest on this source alone


def take_source_out(codec: DumpCodec, dump_dir: str, name: str, *, apply: bool) -> TakenOut:
    """Without `apply` only what would go. What the program read from the source goes with it. A row that somebody wrote or
    reviewed and that rests on this source alone stops it: that is for a person to move or delete."""
    with codec.change(dump_dir) as unit:
        rows = unit.everything()
        if not any(row["name"] == name for row in own_sources(rows.table("source"))):  # a link to another KB is removed by link.py
            return TakenOut(False, f"this knowledge base has no source {name!r}")
        cited = {str(ev["row_key"]) for ev in rows.table("evidence") if ev["source"] == name}
        elsewhere = {str(ev["row_key"]) for ev in rows.table("evidence") if ev["source"] != name}
        bare = sorted(cited - elsewhere)
        left, taken = take_out(rows, bare)
        going = sorted({key for content in taken.values() for key in content.keys()} | set(bare))
        looked = {str(review["row_key"]) for review in rows.table("review")}
        held = []
        for key in going:
            row = rows.get(*parse_row_key(key))
            if row is not None and (key in looked or row.get("origin") != "extract" or row.get("confidence") == "confirmed"):
                held.append(key)
        chunks = {str(c["chunk_id"]) for c in left.table("chunk") if c["source"] == name}
        done = TakenOut(
            not held, "", len(chunks), tuple(key for key in going if parse_row_key(key)[0] in ("node", "edge")),
            sum(1 for ev in rows.table("evidence") if ev["source"] == name and str(ev["row_key"]) in elsewhere), tuple(held),
        )
        if held or not apply:
            return done
        left.delete("source", (name,))
        left.set_table("evidence", [ev for ev in left.table("evidence") if ev["source"] != name])
        left.set_table("chunk", [c for c in left.table("chunk") if c["source"] != name])
        left.set_table("chunk_node", [link for link in left.table("chunk_node") if str(link["chunk_id"]) not in chunks])
        unit.become(left, of=unit.mark())
        if refused := unit.keep():
            return TakenOut(False, "; ".join(one.format() for one in refused))
        return done
