"""Build use case: apply pending migrations, compute fingerprint, rebuild store."""

from __future__ import annotations

from dataclasses import dataclass

from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.application.migrate_uc import apply_pending_migrations
from gungye_wiki.application.texts_uc import take_older_texts
from gungye_wiki.domain.derived import compute_fingerprint
from gungye_wiki.domain.faults import RowsRefused
from gungye_wiki.domain.model import Rows, StoreDivergedError
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.personal_data import Settings
from gungye_wiki.domain.record_date import all_times
from gungye_wiki.ports.protocols import Clock, DumpCodec, KnowledgeStore, codec_restore_documents, codec_text_keeper
from gungye_wiki.ports.rows import Key, Row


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
    personal: Settings | None = None,
) -> BuildResult:
    """`personal`: the rules of kb.toml. Without them no text is taken from an older database."""
    try:
        if (restore := codec_restore_documents(codec)) is not None:
            if errors := restore(codec, dump_dir):
                return BuildResult(ok=False, errors=errors)
        rows, state, uids, times = _stored(codec, dump_dir)
    except (ValueError, OSError) as exc:
        return BuildResult(ok=False, errors=[str(exc)])
    mig_res = apply_pending_migrations(codec, clock, dump_dir, pack, (rows, state))
    if not mig_res.ok:
        return BuildResult(ok=False, errors=mig_res.errors)

    if mig_res.applied:
        rows, state, uids, times = _stored(codec, dump_dir)
    # A database of the version before holds the texts of the passages, which no SQL file says. A codec that keeps none has no such thing.
    if (
        personal is not None
        and (keeper := codec_text_keeper(codec)) is not None
        and take_older_texts(keeper, store, dump_dir, rows.table("chunk"), personal)
    ):
        rows, state, uids, times = _stored(codec, dump_dir)
    fp = compute_fingerprint(pack.raw_fingerprint, state)
    try:
        warning = store.rebuild(
            rows, pack, fp, discard=discard_db_changes, uids=uids, dates=all_times(rows, times),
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
