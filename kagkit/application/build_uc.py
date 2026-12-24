"""Build use case: apply pending migrations, compute fingerprint, rebuild store."""

from __future__ import annotations

from dataclasses import dataclass

from kagkit.application.locking import locks_dumps
from kagkit.application.migrate_uc import apply_pending_migrations
from kagkit.domain.derived import compute_fingerprint
from kagkit.domain.faults import RowsRefused
from kagkit.domain.links import without_links
from kagkit.domain.model import Rows, StoreDivergedError
from kagkit.domain.pack_schema import Pack
from kagkit.domain.record_date import all_times
from kagkit.ports.protocols import Clock, DumpCodec, KnowledgeStore
from kagkit.ports.rows import Key, Row


@dataclass(frozen=True)
class BuildResult:
    ok: bool
    fingerprint: str = ""
    counts: dict[str, int] | None = None
    applied_migrations: list[str] | None = None
    errors: list[str] | None = None
    warning: str | None = None


def _stored(codec: DumpCodec, dump_dir: str) -> tuple[Rows, str, dict[tuple[str, Key], int], dict[str, list[Row]]]:
    """One state: the rows, its fingerprint, the numbers of the rows and their times."""
    with codec.look(dump_dir) as seen:
        return seen.everything(), seen.mark(), seen.uids(), seen.times()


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
        rows, state, uids, times = _stored(codec, dump_dir)
    except ValueError as exc:
        return BuildResult(ok=False, errors=[str(exc)])
    mig_res = apply_pending_migrations(codec, clock, dump_dir, pack, rows)
    if not mig_res.ok:
        return BuildResult(ok=False, errors=mig_res.errors)

    if mig_res.applied:
        rows, state, uids, times = _stored(codec, dump_dir)
    fp = compute_fingerprint(pack.raw_fingerprint, state)
    try:
        warning = store.rebuild(
            without_links(rows), pack, fp, discard=discard_db_changes, uids=uids, dates=all_times(rows, times),
        )
    except RowsRefused as exc:
        return BuildResult(ok=False, errors=exc.faults)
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
