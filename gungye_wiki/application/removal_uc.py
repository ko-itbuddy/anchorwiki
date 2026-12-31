"""Delete, restore and purge rows. Nothing else changes the lines of `deleted_row`, see domain/removal.py."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.application.migrate_uc import upgraded_rows
from gungye_wiki.application.negative_proof_uc import verify_cleanup_canary
from gungye_wiki.domain.decision import back_in_force, refuted_directly, standing
from gungye_wiki.domain.grouping import is_calculated
from gungye_wiki.domain.links import without_unused
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.removal import DELETABLE, DELETED, LIVE, PURGED, Deletions, take_out
from gungye_wiki.domain.row_hash import parse_row_key
from gungye_wiki.domain.row_time import as_text, times_of
from gungye_wiki.domain.shell_words import in_powershell, quoted
from gungye_wiki.ports.protocols import Clock, DumpCodec, RowChecker
from gungye_wiki.ports.record_history import RecordHistory
from gungye_wiki.ports.rows import Why

NO_ID = "none"
_PROBE = "reason"
TABLE = "deleted_row"
_ENDS = {"node": ("id",), "edge": ("src", "dst")}


@dataclass(frozen=True)
class Removal:
    ok: bool
    error: str = ""
    keys: tuple[str, ...] = ()  # the named rows
    with_them: tuple[str, ...] = ()  # what goes or comes with them
    beside: dict[str, int] = field(default_factory=dict)  # table -> how many of its rows a deletion takes along
    behind: dict[str, str] = field(default_factory=dict)  # what stays in the deletion -> why
    decisions: tuple[str, ...] = ()  # what changes about the decisions in force
    notes: tuple[str, ...] = ()  # what else the lines hold of the named rows
    refused: str = ""  # a preview of what --apply would not do, and what to do about it
    applied: bool = False


def _known(keys: Collection[str]) -> tuple[str, ...]:
    if not keys:
        raise ValueError("empty input: no row key was given")
    for key in keys:
        if parse_row_key(key)[0] not in DELETABLE:
            raise ValueError(f"{key}: only a node, relation or term is deleted or restored; what hangs on it goes with it")
    return tuple(sorted(set(keys)))


def reason_problem(codec: DumpCodec, stored: Rows, reason: str) -> str:
    """A reason is written by hand into the dumps: what may stand in no row may not stand in it."""
    if not reason.strip():
        return "--reason must say why"
    probe = {"id": _PROBE, "type": "", "label": "", "summary": reason, "attrs_json": "{}", "origin": "owner", "confidence": "heuristic"}
    rows = stored.copy()
    while rows.get("node", (probe["id"],)) is not None:
        probe["id"] += "_"
    rows.upsert("node", probe)
    refused = codec.screen(rows, stored, [("node", (probe["id"],))])[1]
    return f"--reason is refused ({refused[0].kind}); nothing was written" if refused else ""


def _decisions(before: Rows, after: Rows, pack: Pack) -> tuple[str, ...]:
    """What a reader is told of a decision now, where it was told something else before."""
    old, new = (standing(rows, pack, refuted=refuted_directly(rows)) for rows in (before, after))

    def said(known: dict, name: str) -> str:
        item = known.get(name)
        return "not there" if item is None else str(item["state"]) + (f" by {item['replaced_by']}" if item.get("replaced_by") else "")

    return tuple(f"{i}: {said(old, i)} -> {said(new, i)}" for i in sorted({*old, *new}) if said(old, i) != said(new, i))


def _notes(deletions: Deletions, keys: Collection[str], live: Rows | None = None) -> tuple[str, ...]:
    def row(key: str) -> dict | None:
        return live.get(*parse_row_key(key)) if live else None

    return tuple(f"{key}: {said}" for key in keys for said in deletions.rounds(key, row(key)))


def _refusal(refused: Sequence) -> str:
    return "; ".join(r.format() for r in refused)


def delete_rows(
    codec: DumpCodec, dump_dir: str, pack: Pack, clock: Clock, keys: Collection[str], *, reason: str,
    reinstates: Collection[str] | None = None, apply: bool = False,
) -> Removal:
    """Without `apply` only what would go. `reinstates`: the decisions that hold again, as the caller has understood it."""
    with codec.change(dump_dir) as unit:
        rows = unit.everything()
        try:
            named = _known(keys)
            if problem := reason_problem(codec, rows, reason):
                return Removal(False, problem, named)
            for key in named:
                if (row := rows.get(*parse_row_key(key))) is not None and is_calculated(pack, parse_row_key(key)[0], row):
                    raise ValueError(f"{key} is a calculated group; uv run scripts/group.py --clear removes the groups")
            back = back_in_force(rows, pack, named)
            given, blocked = sorted(set(reinstates or ()) - {NO_ID}), ""
            if back != given:
                wanted = " ".join(f"--reinstates {quoted(i)}" for i in back or [NO_ID]) + in_powershell(*back)
                problem = f"this brings {', '.join(back) or 'no decision'} back into force; say so: {wanted}"
                if apply or reinstates:
                    return Removal(False, problem, named)
                blocked = problem
            taken = take_out(rows, named)[1]
            going = {k for c in taken.values() for k in c.keys()}
            times = times_of(rows, unit.times(going), going)
            now, applied = as_text(clock.now()), [str(m["version"]) for m in rows.table("schema_migration")]
            known = unit.deletions()
            left, deletions = known.delete(
                rows, named, now, reason, {k: (t["created_at"], t["updated_at"]) for k, t in times.items()}, applied)
            if apply:
                unit.become(left, of=unit.mark())
                if refused := unit.keep(Why(deletions=deletions)):
                    return Removal(False, _refusal(refused), named)
        except ValueError as exc:
            return Removal(False, str(exc))
        hung = sorted(going - set(named))
        beside = {table: sum(len(c.rows.get(table, ())) for c in taken.values()) for table in ("review", "evidence", "node_concept")}
        return Removal(True, "", named, tuple(hung), beside, decisions=_decisions(rows, left, pack), notes=_notes(known, named, rows), refused=blocked, applied=apply)


def restore_rows(
    codec: DumpCodec, dump_dir: str, pack: Pack, clock: Clock, keys: Collection[str], check_rows: RowChecker, *, apply: bool = False
) -> Removal:
    """All of `keys` or none. What no longer fits stays in the deletion and is named."""
    with codec.change(dump_dir) as unit:
        rows, known = unit.everything(), unit.deletions()
        try:
            named = _known(keys)
            done = known.restore(
                rows, named, as_text(clock.now()), pack, lambda back, applied: upgraded_rows(back, pack, applied, rows.table("schema_migration")),
                lambda back: check_rows(back, pack))
            refused = codec.screen(done.rows, rows)[1]  # the guard may have learned of a KB since
            if not refused and apply:
                unit.become(done.rows, of=unit.mark())
                refused = unit.keep(Why(deletions=done.deletions, restored=done.times))
            if refused:
                return Removal(False, _refusal(refused), named)
        except ValueError as exc:
            return Removal(False, str(exc))
        return Removal(True, "", named, tuple(k for k in done.came if k not in named), behind=done.behind, decisions=_decisions(rows, done.rows, pack),
                       notes=_notes(known, named), applied=apply)


def purge_rows(codec: DumpCodec, dump_dir: str, clock: Clock, keys: Collection[str], *, apply: bool = False) -> Removal:
    """The text of these deletions leaves the dumps; it stays in the history of git. A row that lives again stays."""
    with codec.change(dump_dir) as unit:
        rows = unit.everything()
        try:
            named = _known(keys)
            known: Deletions = unit.deletions()
            if lost := set(known.lost(rows)) & set(named):
                raise ValueError(f"only a deletion still holds {min(lost)}: settle it first with restore.py or delete.py")
            with_it = known.dependents_of(key for key in named if known.status(key) == DELETED)
            taken = [e for key in {*named, *with_it} if known.status(key) != PURGED for e in known.entries.get(key, ())]
            held = {*with_it, *(k for e in taken for k in e.content.keys())}
            notes = tuple(f"{key}: the row itself stays, only the text of its earlier deletions goes" for key in named if known.status(key) == LIVE)
            deletions = known.purge(named, as_text(clock.now()), known.revived(rows))
            ends = {str(row[c]) for key in {*named, *with_it} for e in known.entries.get(key, ()) for t, cs in _ENDS.items() for row in e.content.rows.get(t, ()) for c in cs}
            left, unused = without_unused(rows, [tables for _, tables in deletions.held()], ends)
            notes += tuple(f"{key} goes for good too: no link and no deletion needs it any more" for key in unused)
            if apply:
                unit.become(left, of=unit.mark())
                if refused := unit.keep(Why(deletions=deletions)):
                    return Removal(False, _refusal(refused), named)
        except ValueError as exc:
            return Removal(False, str(exc))
        return Removal(True, "", named, tuple(sorted(held - set(named))), notes=notes, applied=apply)


@dataclass(frozen=True)
class Gone:
    key: str
    at: str  # "" = unknown
    who: str  # "" = unknown, or not committed yet
    reason: str
    label: str
    hung: int  # rows that went with it
    state: str  # what can be done with it


def _said(line: Mapping[str, Any]) -> tuple[Any, ...]:
    """What makes a line this one deletion or purge, also where the text that it held is gone since."""
    return line["row_key"], line["deleted_at"], line["purged_at"], line["reason"]


def list_deletions(codec: DumpCodec, dump_dir: str, history: RecordHistory) -> list[Gone]:
    """What is deleted now, the newest first. The date only sorts the list; it decides nothing."""
    with codec.look(dump_dir) as seen:
        known = seen.deletions()
    if not known.keys():
        return []
    committed = {_said(codec.parse_table(TABLE, line)[0]): who for line, who in history.authors(TABLE).items()}
    found = []
    for key in known.keys():
        told = [e for e in known.entries[key] if e.n % 2 and (e.line["purged_at"] or e.n == known.top(key) and e.line["moved_at"] is None)]
        last = max(told, key=lambda e: str(e.line["purged_at"] or e.line["deleted_at"] or ""))
        purged, held = known.status(key) == PURGED, known.holding(key)
        own = [row for e in held for row in e.content.own(key)]
        took = "; a tool took it too" if any(e.went and e.n == known.top(key) - 1 for e in known.entries[key]) else ""
        found.append(Gone(
            key, str(last.line["purged_at"] or last.line["deleted_at"] or ""), committed.get(_said(last.line), ""),
            str(last.line["reason"] or ""), str(own[-1].get("label", "")) if own else "",
            len({k for e in held for k in e.content.keys()} - {key}), "purged" if purged else "restorable" + took if own else "its text is in no line"))
    return sorted(sorted(found, key=lambda g: g.key), key=lambda g: g.at, reverse=True)


def verify_before_cleanup(present_samples: Sequence[str], finder: Callable[[str], bool]) -> tuple[bool, str]:
    """Run a canary check on definitely-present items before deleting vanished-original rows."""
    ok, missed = verify_cleanup_canary(present_samples, finder)
    if ok:
        return True, ""
    if not present_samples:
        return False, "cleanup refused: no known-present sample items given for the canary check"
    return False, f"cleanup refused: canary missed known-present item(s): {', '.join(missed)}"
