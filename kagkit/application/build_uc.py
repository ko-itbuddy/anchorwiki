"""Build use case: apply pending migrations, compute fingerprint, rebuild store."""

from __future__ import annotations

from dataclasses import dataclass

from kagkit.application.migrate_uc import apply_pending_migrations
from kagkit.domain.derived import compute_fingerprint
from kagkit.domain.pack_schema import Pack
from kagkit.domain.validator import validate_rows
from kagkit.ports.protocols import Clock, DumpCodec, KnowledgeStore


@dataclass(frozen=True)
class BuildResult:
    ok: bool
    fingerprint: str = ""
    counts: dict[str, int] | None = None
    applied_migrations: list[str] | None = None
    errors: list[str] | None = None


def build_kb(
    codec: DumpCodec,
    store: KnowledgeStore,
    clock: Clock,
    dump_dir: str,
    pack: Pack,
) -> BuildResult:
    mig_res = apply_pending_migrations(codec, clock, dump_dir, pack)
    if not mig_res.ok:
        return BuildResult(ok=False, errors=mig_res.errors)

    rows = codec.read(dump_dir)
    val_errors = validate_rows(rows, pack)
    if val_errors:
        return BuildResult(ok=False, errors=val_errors)

    fp = compute_fingerprint(pack.raw_fingerprint, codec.fingerprint(dump_dir))
    store.rebuild(rows, pack, fp)
    return BuildResult(
        ok=True,
        fingerprint=fp,
        counts=rows.counts(),
        applied_migrations=mig_res.applied,
        errors=[],
    )
