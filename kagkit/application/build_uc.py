"""Build use case: apply pending migrations, compute fingerprint, rebuild store."""

from __future__ import annotations

from dataclasses import dataclass

from kagkit.application.locking import locks_dumps
from kagkit.application.migrate_uc import apply_pending_migrations
from kagkit.domain.derived import compute_fingerprint
from kagkit.domain.links import without_links
from kagkit.domain.model import StoreDivergedError
from kagkit.domain.pack_schema import Pack
from kagkit.domain.record_date import all_times
from kagkit.domain.validator import validate_rows
from kagkit.ports.protocols import Clock, DumpCodec, KnowledgeStore


@dataclass(frozen=True)
class BuildResult:
    ok: bool
    fingerprint: str = ""
    counts: dict[str, int] | None = None
    applied_migrations: list[str] | None = None
    errors: list[str] | None = None
    warning: str | None = None


@locks_dumps
def build_kb(
    codec: DumpCodec,
    store: KnowledgeStore,
    clock: Clock,
    dump_dir: str,
    pack: Pack,
    *,
    discard_db_changes: bool = False,
) -> BuildResult:
    try:
        dumps = codec.load(dump_dir)
    except ValueError as exc:
        return BuildResult(ok=False, errors=[str(exc)])
    mig_res = apply_pending_migrations(codec, clock, dump_dir, pack, dumps.rows)
    if not mig_res.ok:
        return BuildResult(ok=False, errors=mig_res.errors)

    if mig_res.applied:
        dumps = codec.load(dump_dir)
    rows = dumps.rows
    val_errors = validate_rows(rows, pack)
    if val_errors:
        return BuildResult(ok=False, errors=val_errors)

    fp = compute_fingerprint(pack.raw_fingerprint, dumps.fingerprint)
    try:
        warning = store.rebuild(
            without_links(rows), pack, fp, discard=discard_db_changes, uids=dumps.uids,
            dates=all_times(rows, dumps.times) if "row_time" in codec.tables else None,
        )
    except StoreDivergedError as exc:
        return BuildResult(ok=False, errors=[str(exc)])
    return BuildResult(
        ok=True,
        fingerprint=fp,
        counts=rows.counts(),
        applied_migrations=mig_res.applied,
        errors=[],
        warning=warning,
    )
