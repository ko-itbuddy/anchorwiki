"""Gives a KB of an older format the times of its rows, as far as its git history tells them."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from kagkit.application.migrate_uc import set_codec
from kagkit.application.record_dates_uc import dates_of_all
from kagkit.domain.model import Rows
from kagkit.domain.record_date import Seen
from kagkit.domain.row_time import as_text, timed_keys, with_merge_attributes
from kagkit.domain.source_date import in_future
from kagkit.ports.protocols import Clock, DumpCodec, WorkspaceFS
from kagkit.ports.record_history import RecordHistory

WITH_TIMES = "sqldump-3"
Times = dict[str, tuple[str | None, str | None]]  # row key -> created, updated


@dataclass(frozen=True)
class TimesMigration:
    error: str = ""
    already: bool = False
    counts: dict[str, int] = field(default_factory=dict)  # rows: `both` times known, only `one`, or `unknown`
    why_unknown: str = ""  # when the history told nothing at all


def _told(rows: Rows, codec: DumpCodec, history: RecordHistory, now: datetime) -> tuple[Times, str]:
    try:
        _, complete = history.head()
    except RuntimeError:
        return {}, "this KB has no git history"
    if not complete:
        return {}, "this clone is shallow; `git fetch --unshallow` brings the history"

    def exactly(seen: Seen | None) -> str | None:
        # `or earlier` is no moment, and a date in the future is no fact.
        return as_text(datetime.fromisoformat(seen.at)) if seen and not seen.or_earlier and not in_future(seen.at, now) else None

    known: Times = {}
    for key, (first, since) in dates_of_all(rows, codec, history).items():
        created, updated = exactly(first), exactly(since)
        if created and updated:
            created = min(created, updated)  # clocks of two computers: what says something then exists then
        if created or updated:
            known[key] = created, updated
    return known, ""


def migrate_times(
    fs: WorkspaceFS, codec: DumpCodec, history: RecordHistory, clock: Clock,
    *, kb_dir: str, dump_dir: str, stored_as: str, apply: bool = False, unknown: bool = False,
) -> TimesMigration:
    """`codec`: the one of the new format; `stored_as`: the format of the KB; `unknown`: do not read the history."""
    if stored_as not in ("sqldump-2", WITH_TIMES):
        return TimesMigration(f"the KB has the format {stored_as}: run `migrate.py --ids --apply` and commit first")
    with codec.locked(dump_dir):
        state = codec.load(dump_dir)
        if state.format_errors:
            return TimesMigration(state.format_errors[0])
        if stored_as == WITH_TIMES and (unknown or state.times):
            return TimesMigration(already=True)
        if unknown:
            known, why = {}, "asked not to read the history"
        elif history.uncommitted():
            return TimesMigration("the dumps differ from the latest commit: commit them first, then their dates are known")
        else:
            known, why = _told(state.rows, codec, history, clock.now())
        counts = Counter(
            "unknown" if key not in known else "both" if all(known[key]) else "one" for key in timed_keys(state.rows)
        )
        done = TimesMigration(counts=dict(counts), why_unknown=why)
        if not apply:
            return done
        attributes, config = fs.join_path(dump_dir, ".gitattributes"), fs.join_path(kb_dir, "kb.toml")
        fs.write_text(attributes, with_merge_attributes(fs.read_text(attributes) if fs.exists(attributes) else ""))
        before = fs.read_text(config)
        set_codec(fs, kb_dir, WITH_TIMES)  # first: an older program must not meet the new file under the old name
        try:
            codec.begin_times(dump_dir, known)
        except (OSError, ValueError) as exc:
            fs.replace_text(config, before)
            return TimesMigration(f"nothing written and kb.toml restored: {exc}")
        return done
