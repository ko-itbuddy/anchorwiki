"""Fetch use case: run VersionControl.fetch per source and write fetch-stamp.json."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field

from kagkit.domain.model import Source
from kagkit.ports.protocols import Clock, DumpCodec, VersionControl, WorkspaceFS

STAMP_REL = ".state/fetch-stamp.json"


@dataclass(frozen=True)
class FetchOutcome:
    ok: bool
    fetched: dict[str, str]
    errors: list[str]
    failed: dict[str, str] = field(default_factory=dict)  # source -> why; the others were fetched


def _resolve_source(raw: dict[str, object], kb_dir: str, fs: WorkspaceFS) -> Source:
    loc = str(raw["location"])
    resolved = loc if loc.startswith(("http://", "https://")) else fs.resolve_path(kb_dir, loc)
    return Source(
        name=str(raw["name"]),
        kind=str(raw["kind"]),
        location=resolved,
        main_branch=str(raw["main_branch"]) if raw["main_branch"] is not None else None,
        settings_json=str(raw["settings_json"]),
    )


def fetch_sources(
    fs: WorkspaceFS,
    codec: DumpCodec,
    clock: Clock,
    vcs_by_kind: dict[str, VersionControl],
    *,
    kb_dir: str,
    dump_dir: str,
    go_on: bool = False,
    leave: Collection[str] = (),
) -> FetchOutcome:
    """With `go_on` a source that fails is only named; its stamp keeps the time it was last fetched.
    `leave` are sources not to touch."""
    sources = codec.read_table(dump_dir, "source")
    if not sources:
        return FetchOutcome(ok=False, fetched={}, errors=["empty input: zero sources registered"])

    stamp_path = fs.join_path(kb_dir, STAMP_REL)
    stamp: dict[str, str] = {}
    if fs.exists(stamp_path):
        try:
            loaded = fs.read_json(stamp_path)
            if isinstance(loaded, dict):
                stamp = {str(k): str(v) for k, v in loaded.items()}
        except Exception:  # noqa: BLE001
            stamp = {}

    now_iso = clock.now().isoformat()
    fetched: dict[str, str] = {}
    failed: dict[str, str] = {}

    for raw in sources:
        if raw["name"] in leave:
            continue
        src = _resolve_source(raw, kb_dir, fs)
        # Web sources are not re-fetched by fetch.py; stamp them if snapshots folder exists.
        if src.kind == "web":
            stamp[src.name] = now_iso
            fetched[src.name] = "snapshot"
            continue
        vcs = vcs_by_kind.get(src.kind) or vcs_by_kind.get("none")
        if vcs is None:
            failed[src.name] = f"no VCS adapter for kind {src.kind!r}"
            continue
        try:
            ok, info = vcs.fetch(src)
        except (RuntimeError, OSError, ValueError) as exc:
            if not go_on:
                raise
            ok, info = False, str(exc)
        if not ok:
            failed[src.name] = info
            continue
        stamp[src.name] = now_iso
        fetched[src.name] = info

    errors = [f"source {name!r}: {why}" for name, why in failed.items()]
    if errors and not go_on:
        return FetchOutcome(ok=False, fetched=fetched, errors=errors, failed=failed)

    fs.mkdir(fs.join_path(kb_dir, ".state"))
    fs.write_json(stamp_path, stamp)
    return FetchOutcome(ok=not errors, fetched=fetched, errors=errors, failed=failed)


def load_fetch_stamp(fs: WorkspaceFS, kb_dir: str) -> dict[str, str] | None:
    stamp_path = fs.join_path(kb_dir, STAMP_REL)
    if not fs.exists(stamp_path):
        return None
    try:
        loaded = fs.read_json(stamp_path)
        if isinstance(loaded, dict):
            return {str(k): str(v) for k, v in loaded.items()}
    except Exception:  # noqa: BLE001
        return None
    return None
