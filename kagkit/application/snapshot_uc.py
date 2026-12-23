"""Snapshot every registered git source before anything reads it."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from kagkit.application.sources import own_sources
from kagkit.domain.model import SourceUnreachableError
from kagkit.domain.told import one_line
from kagkit.ports.protocols import DumpCodec, SourceSnapshotter, WorkspaceFS


@dataclass(frozen=True)
class SnapshotPlan:
    redirects: dict[str, str]
    names: frozenset[str]
    notes: tuple[str, ...] = ()
    read: tuple[tuple[str, str, str], ...] = ()  # (source, commit, when it was committed)


def _ago(then: str, now: datetime) -> str:
    try:
        seconds = (now - datetime.fromisoformat(then)).total_seconds()
    except (ValueError, TypeError):  # no date, or one without a time zone
        return "at an unknown time"
    for size, unit in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            count = int(seconds // size)
            return f"{count} {unit}{'s' if count > 1 else ''} ago"
    return "just now"


def age_of_read(
    read: Sequence[tuple[str, str, str]], stamp: Mapping[str, str] | None, names: Collection[str], now: datetime,
    unread: Collection[str] = (),
) -> str:
    """One line: which commit of each source was read and how old it is, "" without sources.

    Sources of the KB's own repository and plain folders are read as they are on this machine.
    `unread` could not be read and are left to `age_of_unread`.
    """
    parts = [f"{name}@{commit[:7]} committed {_ago(when, now)}" for name, commit, when in read]
    known = {name for name, _, _ in read}
    parts += [
        f"{name} from this machine, last checked {_ago(at, now) if (at := (stamp or {}).get(name)) else 'never'}"
        for name in sorted(set(names) - known - set(unread))
    ]
    return one_line("; ".join(parts))


def age_of_unread(unread: Collection[str], stamp: Mapping[str, str] | None, now: datetime) -> str:
    """One line: when each source that cannot be read now was last read, "" without such a source."""
    parts = []
    for name in sorted(unread):
        at = (stamp or {}).get(name)
        ago = _ago(at, now).replace("just now", "less than a minute ago") if at else ""
        parts.append(f"{name}, last read {ago}" if ago else f"{name}, not known when it was last read")
    return one_line("; ".join(parts))


def snapshot_sources(
    fs: WorkspaceFS,
    codec: DumpCodec,
    snapshotter: SourceSnapshotter,
    *,
    kb_dir: str,
    dump_dir: str,
    require_path: bool,
    unreached: dict[str, str] | None = None,
    nowhere: str = "",
) -> SnapshotPlan:
    """One source that cannot be reached stops everything, unless `unreached` is given: then its
    reason is put there, and its place is `nowhere`, so that its local content is not read by mistake."""
    redirects: dict[str, str] = {}
    names: set[str] = set()
    rows = own_sources(codec.read_table(dump_dir, "source"))
    places = [
        (str(raw["name"]), str(raw["location"]), fs.resolve_path(kb_dir, str(raw["location"])),
         str(raw["main_branch"]) if raw.get("main_branch") is not None else None)
        for raw in rows
        if str(raw["kind"]) != "web" and not str(raw["location"]).startswith(("http://", "https://"))
    ]
    snapshotter.prepare(kb_dir, [(resolved, branch) for _, _, resolved, branch in places])
    note = snapshotter.check_kb_repo(kb_dir)
    for name, location, resolved, branch in places:
        try:
            path = snapshotter.snapshot(name, resolved, branch, kb_dir=kb_dir, require_path=require_path)
        except SourceUnreachableError as exc:
            if unreached is None:
                raise
            unreached[name] = str(exc).removeprefix(f"source {name!r}: ")
            path = nowhere
        if path is None:
            continue
        if redirects.get(resolved, path) != path:
            raise SourceUnreachableError(
                f"source {name!r}: another source reads {location!r} from a different branch"
            )
        redirects[resolved] = path
        names.add(name)
    return SnapshotPlan(redirects, frozenset(names), (note,) if note else (), read=tuple((name, *at) for name, at in sorted(snapshotter.commits_read().items())))
