"""C19: what the lines beside the rows say, about times and deletions, agrees with the rows and with itself."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from kagkit.domain.model import DumpState, Rows
from kagkit.domain.removal import LIVE, PURGED
from kagkit.domain.row_hash import parse_row_key, row_key_for_row
from kagkit.domain.row_time import MERGE_ATTRIBUTES, TIMED_TABLES, as_text, times_of
from kagkit.domain.shell_words import in_powershell, quoted
from kagkit.ports.protocols import DumpCodec, WorkspaceFS

_SLOW_CLOCK = timedelta(minutes=5)  # two computers never agree to the second


def unusable_keys(codec: DumpCodec, rows: Rows) -> list[str]:
    """Rows whose name no key can hold, so that nothing can be said about their times. Our own writer refuses them."""
    found = []
    for table in TIMED_TABLES if "row_time" in codec.tables else ():
        for row in rows.table(table):
            try:
                row_key_for_row(table, row)
            except ValueError as exc:
                found.append(f"{table}: {exc}")
    return found


def _wrong(state: DumpState) -> list[str]:
    known = state.deletions
    found = []
    for key, content in sorted(state.beside.items()):
        names = ", ".join(content.keys()[:3]) + (f" and {len(content.keys()) - 3} more" if len(content.keys()) > 3 else "")
        if known.status(key) == PURGED:
            found.append(f"{names or key} stands beside the purge mark of {key}: the next write destroys it and nothing restores it; copy what is wanted")
        else:
            found.append(f"{names or key} stands beside the deletion of {key}: the next write moves it in; restore.py {quoted(key)} keeps it{in_powershell(key)}")
    found += [f"the deletions of {key} still hold text that a purge took: the next write destroys it" for key in known.unclean()]
    for key in known.revived(state.rows):
        purge = f"uv run scripts/delete.py --purge {quoted(key)} --apply{in_powershell(key)}"
        found.append(f"{key}: its older text was purged, and a branch that did not know it deleted or restored the row, so the text may be back. " + (
            f"Look at the row; {purge} settles it" if known.status(key) == LIVE else
            f"To keep the row: uv run scripts/restore.py {quoted(key)} --apply{in_powershell(key)}, look at its text, then {purge}. Without the restore the purge takes the row for good"))
    for key in known.lost(state.rows):
        table, pk = parse_row_key(key)
        missing = [end for end in (pk[0], pk[2]) if state.rows.get("node", (end,)) is None] if table == "edge" else []
        back = f"{missing[0]} is gone, so" if missing else f"restore.py {quoted(key)} brings it back{in_powershell(key)},"
        found.append(f"{key} is in no live table and not deleted by its count: {back} delete.py {quoted(key)} settles it{in_powershell(key)}")
    found += [
        f"{key}: updated_at is before created_at"
        for key, lines in sorted(state.times.items()) for line in lines
        if line["created_at"] and line["updated_at"] and line["updated_at"] < line["created_at"]
    ]
    return found


def _unclear(state: DumpState, now: datetime | None) -> list[str]:
    told = times_of(state.rows, state.times)
    other = sum(line["updated_at"] is None and any(x["updated_at"] for x in state.times[key]) for key, line in told.items())
    unknown = sum(line["created_at"] is None or line["updated_at"] is None for line in told.values()) - other
    unknown += sum(len(state.rows.table(t)) for t in TIMED_TABLES) - len(told)
    latest = as_text(now + _SLOW_CLOCK) if now else ""
    ahead = sum(any((line[c] or "") > latest for c in ("created_at", "updated_at")) for line in told.values()) if now else 0
    counts = (
        (sum(len(lines) > 1 for lines in state.times.values()), "rows with lines of both sides of a merge, which the next write joins"),
        (unknown, "rows without a known time"), (other, "rows whose date is of another content"), (ahead, "rows with a time in the future"),
    )
    return [f"{count} {what}" for count, what in counts if count]


def times_and_deletions(
    fs: WorkspaceFS, codec: DumpCodec, state: DumpState, dump_dir: str, now: datetime | None, again: Sequence[str] = ()
) -> tuple[bool, str, bool]:
    """(whether it holds, what is wrong or was counted, whether it is a warning). `again`: from `drawn_again`."""
    if "row_time" not in codec.tables:
        return True, "0 (this format keeps no times)", False
    wrong = _wrong(state)
    soft: list[str] = []
    path = fs.join_path(dump_dir, ".gitattributes")
    lines = fs.read_text(path).splitlines() if fs.exists(path) else []
    if missing := [line for line in MERGE_ATTRIBUTES.splitlines() if line not in lines]:
        lacks = f"dumps/.gitattributes lacks {'; '.join(missing)}"
        how = (f"add the line{'s' * (len(missing) > 1)} to that file" if state.uids else
               "`uv run scripts/migrate.py --format --kb <dir>` adds it, moving the KB to sqldump-4")
        if not state.uids and missing == ["review.sql merge=union"]:  # without numbers git may as well stop there: no fault
            soft.append(f"{lacks}: without it git stops when two branches each add a review; {how}")
        else:
            wrong.append(f"{lacks}: without it every merge stops at these files; {how}")
    if wrong:
        return False, "; ".join(wrong[:5]) + (f"; +{len(wrong) - 5} more" if len(wrong) > 5 else ""), False
    if unclear := [*soft, *again[:5],*([f"+{len(again) - 5} more such rows"] if len(again) > 5 else []), *_unclear(state, now)]:
        return True, "; ".join(unclear), True
    return True, str(len(state.times) + len(state.deletions.entries)), False
