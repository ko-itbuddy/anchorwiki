"""Snapshot every registered git source before anything reads it."""

from __future__ import annotations

from dataclasses import dataclass

from kagkit.domain.model import SourceUnreachableError
from kagkit.ports.protocols import DumpCodec, SourceSnapshotter, WorkspaceFS


@dataclass(frozen=True)
class SnapshotPlan:
    redirects: dict[str, str]
    names: frozenset[str]
    notes: tuple[str, ...] = ()


def snapshot_sources(
    fs: WorkspaceFS,
    codec: DumpCodec,
    snapshotter: SourceSnapshotter,
    *,
    kb_dir: str,
    dump_dir: str,
    require_path: bool,
) -> SnapshotPlan:
    redirects: dict[str, str] = {}
    names: set[str] = set()
    rows = codec.read_table(dump_dir, "source")
    places = [str(raw["location"]) for raw in rows if not str(raw["location"]).startswith(("http://", "https://"))]
    if refusal := fs.refusal_to_read(kb_dir, [fs.resolve_path(kb_dir, place) for place in places]):
        raise SourceUnreachableError(refusal)
    note = snapshotter.check_kb_repo(kb_dir)
    for raw in rows:
        name = str(raw["name"])
        location = str(raw["location"])
        if str(raw["kind"]) == "web" or location.startswith(("http://", "https://")):
            continue
        resolved = fs.resolve_path(kb_dir, location)
        branch = str(raw["main_branch"]) if raw.get("main_branch") is not None else None
        path = snapshotter.snapshot(name, resolved, branch, kb_dir=kb_dir, require_path=require_path)
        if path is None:
            continue
        if redirects.get(resolved, path) != path:
            raise SourceUnreachableError(
                f"source {name!r}: another source reads {location!r} from a different branch"
            )
        redirects[resolved] = path
        names.add(name)
    return SnapshotPlan(redirects, frozenset(names), (note,) if note else ())
