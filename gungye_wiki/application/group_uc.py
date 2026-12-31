"""Run a grouping algorithm and store its result. Nothing else writes groups; see domain/grouping.py."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Protocol, TypeVar

from gungye_wiki.application.gateway import apply_gateway_changes
from gungye_wiki.application.index_uc import map_was_drawn
from gungye_wiki.domain.grouping import (
    Group,
    GroupEdge,
    GroupingFailed,
    GroupNode,
    Stored,
    UnknownGrouper,
    broken_rules,
    group_membership_drift,
    grouping_input,
    input_hash,
    look,
    memberships,
    missing_places,
    renamed_groups,
    rows_of,
    stored_rows,
    orphaned_group_words,
    words_on_groups,
)
from gungye_wiki.domain.model import Change, Rows
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.refuted import without
from gungye_wiki.ports.protocols import DumpCodec, RowChecker

Item = TypeVar("Item", GroupNode, GroupEdge)
Answer = tuple[str, str, list[Group]]  # name and version that the algorithm gives itself, and its groups


class Run(Protocol):
    def __call__(self, nodes: Sequence[GroupNode], edges: Sequence[GroupEdge], seed: int = 0) -> Answer:
        """Let the algorithm work once. `seed` differs between two runs whose results have to be the same."""
        ...


@dataclass(frozen=True)
class Grouped:
    ok: bool
    error: str = ""
    version: str = ""
    nodes: int = 0  # what the algorithm was given
    edges: int = 0
    mapped: bool = False  # `map.py` has read a source here
    groups: int = 0
    members: int = 0
    added: int = 0  # rows, also those that say something else now
    removed: int = 0
    written: bool = False
    renamed: tuple[tuple[str, str], ...] = ()  # (old key, new key) of groups with the same members
    words: tuple[str, ...] = ()  # everyday words that stood on a group, each with its group; they go


def _same(groups: Sequence[Group]) -> list[tuple[str, str, list[str]]]:
    return sorted((name, label, sorted(members)) for name, label, members in groups)


def _mixed(items: Sequence[Item]) -> list[Item]:
    """In an order that has nothing to do with the one they came in, and is the same everywhere."""
    return sorted(items, key=lambda item: hashlib.sha256(repr(item).encode("utf-8", "surrogatepass")).digest())


def _calculate(named: str, run: Run, nodes: list[GroupNode], edges: list[GroupEdge]) -> tuple[str, list[Group]]:
    """Version and groups, once they keep the contract of docs/grouper.md."""
    name, version, groups = run(nodes, edges, 0)
    if name != named:
        raise GroupingFailed(f"kb.toml names {named!r}, and the algorithm calls itself {name!r}")
    if not version.strip():
        raise GroupingFailed(f"{named!r} gives no version")
    if wrong := broken_rules(nodes, groups):
        more = f"; +{len(wrong) - 5} more" if len(wrong) > 5 else ""
        raise GroupingFailed(f"{named!r} gave a result that cannot be stored: {'; '.join(wrong[:5])}{more}")
    if _same(run(_mixed(nodes), _mixed(edges), 1)[2]) != _same(groups):
        raise GroupingFailed(f"{named!r} gives another result when the same input comes in another order")
    return version, groups


def is_current(rows: Rows, pack: Pack, named: str, run: Run) -> bool:
    """Whether a run would give what is stored. The algorithm only says its version, on an empty input."""
    found = look(rows, pack, named)
    try:
        return found.current and run([], [], 0)[:2] == (named, found.version)
    except UnknownGrouper:
        raise
    except GroupingFailed:
        return False  # the run on the whole input says why


def run_grouping(codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, named: str, run: Run, *, dry_run: bool = False) -> Grouped:
    """The whole result replaces the stored one, or nothing is written. The knowledge base is locked only for the write."""
    if missing := missing_places(pack):
        return Grouped(False, f"pack {pack.name!r} has no place for groups; copy {', '.join(missing)} from packs/code-repo/types.toml")
    try:
        with codec.look(dump_dir) as unit:
            rows = unit.everything()
        nodes, edges = grouping_input(rows, pack)
        version, groups = _calculate(named, run, nodes, edges)
        given = input_hash(nodes, edges)
        done = Grouped(
            True, version=version, nodes=len(nodes), edges=len(edges), mapped=map_was_drawn(rows), groups=len(groups), members=sum(len(g.members) for g in groups))
        return _replace(codec, dump_dir, pack, check_rows, rows_of(named, version, given, groups), given, dry_run, done)
    except UnknownGrouper:
        raise
    except ValueError as exc:  # also text that no file can hold
        return Grouped(False, str(exc))


def clear_groups(codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, *, dry_run: bool = False) -> Grouped:
    """Take every stored group out, of whatever algorithm."""
    return _replace(codec, dump_dir, pack, check_rows, {}, "", dry_run, Grouped(True))


def _replace(codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, wanted: Stored, given: str, dry_run: bool, done: Grouped) -> Grouped:
    with codec.change(dump_dir) as unit:
        rows = unit.everything()
        if given and input_hash(*grouping_input(rows, pack)) != given:
            return Grouped(False, "the knowledge base changed while the groups were calculated; run it again")
        stored = stored_rows(rows, pack)
        new = [Change("upsert", *wanted[k]) for k in sorted(wanted) if stored.get(k) != wanted[k]]
        gone = [Change("delete", *stored[k]) for k in sorted(stored.keys() - wanted.keys())]
        before, after = memberships(stored), memberships(wanted)
        affected = {
            group for group, members in before.items()
            if members != after.get(group) or stored.get(f"node:{group}") != wanted.get(f"node:{group}")
        }
        affected.update(str(ch.row["id"]) for ch in gone if ch.table == "node")
        affected.update(orphaned_group_words(rows, pack))
        if group_membership_drift(stored):
            affected.update(before)
        words = words_on_groups(rows, pack, affected)
        done = replace(
            done, added=len(new), removed=len(gone) + len(words), renamed=renamed_groups(stored, wanted) if wanted else (),
            words=tuple(sorted(filter(None, words.values()))))
        if not new and not gone and not words:
            return done
        updated, result = apply_gateway_changes(without(rows, words), [*gone, *new], pack, check_rows, by_tool=True)
        if not result.ok:
            return Grouped(False, result.error)
        if refused := codec.screen(updated, rows)[1]:  # a part of a result is no result
            return Grouped(False, f"nothing was written: {'; '.join(r.format() for r in refused[:5])}")
        if not dry_run:
            unit.become(updated, of=unit.mark())
            unit.keep()
        return replace(done, written=not dry_run)
