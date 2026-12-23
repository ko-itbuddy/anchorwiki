"""Gives a KB of an older format the times of its rows, as far as its git history tells them."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from kagkit.application.migrate_uc import set_codec
from kagkit.application.record_dates_uc import dates_of_all
from kagkit.domain.model import Rows
from kagkit.domain.record_date import Seen
from kagkit.domain.row_time import SINCE, as_text, lines_from_history, timed_keys, with_merge_attributes
from kagkit.domain.source_date import in_future
from kagkit.ports.protocols import Clock, DumpCodec, WorkspaceFS
from kagkit.ports.record_history import RecordHistory

WITH_TIMES = "sqldump-3"
Times = dict[str, tuple[str | None, str | None]]  # row key -> created, updated


@dataclass(frozen=True)
class TimesMigration:
    error: str = ""
    already: bool = False  # nothing is left to do
    counts: dict[str, int] = field(default_factory=dict)  # rows: `both` times known, only `one`, or `unknown`
    why_unknown: str = ""  # when the history told nothing at all


def _told(rows: Rows, codec: DumpCodec, history: RecordHistory, now: datetime) -> tuple[Times | None, str]:
    try:
        _, complete = history.head()
    except RuntimeError:
        return None, "this KB has no git history"
    if not complete:
        return None, "this clone is shallow; `git fetch --unshallow` brings the history"

    def exactly(seen: Seen | None) -> str | None:
        # `or earlier` is no moment, and a date in the future is no fact.
        return as_text(datetime.fromisoformat(seen.at)) if seen and not seen.or_earlier and not in_future(seen.at, now) else None

    known: Times = {}
    for key, (first, since) in dates_of_all(rows, codec, history).items():
        if (dates := (exactly(first), exactly(since))) != (None, None):
            known[key] = dates
    return known, ""


def migrate_times(
    fs: WorkspaceFS, codec: DumpCodec, history: RecordHistory, clock: Clock,
    *, kb_dir: str, dump_dir: str, stored_as: str, apply: bool = False, unknown: bool = False,
) -> TimesMigration:
    """`codec`: the one of the new format; `stored_as`: the format of the KB; `unknown`: do not read the history."""
    if stored_as not in ("sqldump-2", WITH_TIMES):
        return TimesMigration(
            f"the KB has the format {stored_as}, in which functions have older names. In this order: "
            "uv run --extra map scripts/migrate.py --ids --apply --kb <dir>, then commit the KB, "
            "then uv run scripts/migrate.py --times --apply --kb <dir>, and commit again"
        )
    with codec.locked(dump_dir):
        state = codec.load(dump_dir)
        if state.format_errors:
            return TimesMigration(state.format_errors[0])
        # The format changes first and the times come last: a run that was stopped in between is gone on with,
        # also when rows were written since. These have times of their own, committed or not.
        begun = stored_as == WITH_TIMES
        if SINCE in state.times:
            return TimesMigration(already=True)
        if unknown:
            known, why = None, "asked not to read the history"
        elif not begun and history.uncommitted():
            return TimesMigration("the dumps differ from the latest commit: commit them first, then their dates are known")
        else:
            known, why = _told(state.rows, codec, history, clock.now())
        if begun and known is None:
            return TimesMigration(already=True, why_unknown=why)
        lines = lines_from_history(state.rows, state.times, known)
        counts = Counter(
            ("unknown", "one", "both")[sum(1 for c in ("created_at", "updated_at") if key in lines and lines[key][c])]
            for key in timed_keys(state.rows)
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
