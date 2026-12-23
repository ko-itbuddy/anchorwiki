"""Delete, restore and purge rows. Nothing else changes the lines of `deleted_row`, see domain/removal.py."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field

from kagkit.application.locking import locks_dumps
from kagkit.application.migrate_uc import upgraded_rows
from kagkit.domain.decision import back_in_force, refuted_directly, standing
from kagkit.domain.model import DumpState, Rows
from kagkit.domain.pack_schema import Pack
from kagkit.domain.removal import DELETED, Deletions, take_out
from kagkit.domain.row_hash import parse_row_key
from kagkit.domain.row_time import as_text, times_of
from kagkit.ports.protocols import Clock, DumpCodec

NO_ID = "none"
_PROBE = "reason"


@dataclass(frozen=True)
class Removal:
    ok: bool
    error: str = ""
    keys: tuple[str, ...] = ()  # the named rows
    with_them: tuple[str, ...] = ()  # what goes or comes with them
    behind: dict[str, str] = field(default_factory=dict)  # what stays in the deletion -> why
    decisions: tuple[str, ...] = ()  # what changes about the decisions in force
    applied: bool = False


def _known(keys: Collection[str]) -> tuple[str, ...]:
    if not keys:
        raise ValueError("empty input: no row key was given")
    for key in keys:
        if parse_row_key(key)[0] not in ("node", "edge"):
            raise ValueError(f"{key}: only a node or a relation is deleted or restored; what hangs on it goes with it")
    return tuple(sorted(set(keys)))


def _reason_problem(codec: DumpCodec, state: DumpState, reason: str) -> str:
    """A reason is written by hand into the dumps: what may stand in no row may not stand in it."""
    if not reason.strip():
        return "--reason must say why"
    probe = {"id": _PROBE, "type": "", "label": "", "summary": reason, "attrs_json": "{}", "origin": "owner", "confidence": "heuristic"}
    rows = state.rows.copy()
    while rows.get("node", (probe["id"],)) is not None:
        probe["id"] += "_"
    rows.upsert("node", probe)
    refused = codec.screen(rows, state.rows, [("node", (probe["id"],))])[1]
    return f"--reason is refused ({refused[0].kind}); nothing was written" if refused else ""


def _decisions(before: Rows, after: Rows, pack: Pack) -> tuple[str, ...]:
    """What a reader is told of a decision now, where it was told something else before."""
    old, new = (standing(rows, pack, refuted=refuted_directly(rows)) for rows in (before, after))

    def said(known: dict, name: str) -> str:
        item = known.get(name)
        return "not there" if item is None else str(item["state"]) + (f" by {item['replaced_by']}" if item.get("replaced_by") else "")

    return tuple(f"{i}: {said(old, i)} -> {said(new, i)}" for i in sorted({*old, *new}) if said(old, i) != said(new, i))


def _refusal(refused: Sequence) -> str:
    return "; ".join(r.format() for r in refused)


@locks_dumps
def delete_rows(
    codec: DumpCodec, dump_dir: str, pack: Pack, clock: Clock, keys: Collection[str], *, reason: str,
    reinstates: Collection[str] | None = None, apply: bool = False,
) -> Removal:
    """Without `apply` only what would go. `reinstates`: the decisions that hold again, as the caller has understood it."""
    state = codec.load(dump_dir)
    try:
        named = _known(keys)
        if problem := _reason_problem(codec, state, reason):
            return Removal(False, problem, named)
        back = back_in_force(state.rows, pack, named)
        given = sorted(set(reinstates or ()) - {NO_ID})
        if back != given and (apply or reinstates):
            wanted = " ".join(f"--reinstates '{i}'" for i in back or [NO_ID])
            return Removal(False, f"this brings {', '.join(back) or 'no decision'} back into force; say so: {wanted}", named)
        taken = take_out(state.rows, named)[1]
        times = times_of(state.rows, state.times, {k for c in taken.values() for k in c.keys()})
        now, applied = as_text(clock.now()), [str(m["version"]) for m in state.rows.table("schema_migration")]
        left, deletions = codec.settled(state).delete(
            state.rows, named, now, reason, {k: (t["created_at"], t["updated_at"]) for k, t in times.items()}, applied)
        if apply and (refused := codec.write(dump_dir, left, deletions=deletions)):
            return Removal(False, _refusal(refused), named)
    except ValueError as exc:
        return Removal(False, str(exc))
    hung = sorted({k for c in taken.values() for k in c.keys()} - set(named))
    return Removal(True, "", named, tuple(hung), decisions=_decisions(state.rows, left, pack), applied=apply)


@locks_dumps
def restore_rows(
    codec: DumpCodec, dump_dir: str, pack: Pack, clock: Clock, keys: Collection[str], *, apply: bool = False
) -> Removal:
    """All of `keys` or none. What no longer fits stays in the deletion and is named."""
    state = codec.load(dump_dir)
    try:
        named = _known(keys)
        done = codec.settled(state).restore(
            state.rows, named, as_text(clock.now()), pack, lambda rows, applied: upgraded_rows(rows, pack, applied))
        refused = codec.screen(done.rows, state.rows)[1]  # the guard may have learned of a KB since
        if not refused and apply:
            refused = codec.write(dump_dir, done.rows, deletions=done.deletions, restored=done.times)
        if refused:
            return Removal(False, _refusal(refused), named)
    except ValueError as exc:
        return Removal(False, str(exc))
    return Removal(True, "", named, tuple(k for k in done.came if k not in named), done.behind, _decisions(state.rows, done.rows, pack), apply)


@locks_dumps
def purge_rows(codec: DumpCodec, dump_dir: str, clock: Clock, keys: Collection[str], *, apply: bool = False) -> Removal:
    """The text of these deletions leaves the dumps; it stays in the history of git."""
    state = codec.load(dump_dir)
    try:
        named = _known(keys)
        known: Deletions = codec.settled(state)
        held = {k for key in named if known.status(key) == DELETED for e in known.entries[key] for k in e.content.keys()}
        deletions = known.purge(named, as_text(clock.now()))
        if apply:
            codec.write(dump_dir, state.rows, deletions=deletions)
    except ValueError as exc:
        return Removal(False, str(exc))
    return Removal(True, "", named, tuple(sorted(held - set(named))), applied=apply)
