"""Add a pack to a knowledge base that exists, or take one out.

What is stopped in between leaves a KB that opens. So a pack that comes is written to `kb.toml` first and its
changes to the dumps last, and a pack that goes the other way round: a pack in `kb.toml` whose changes are not
recorded is only pending, and the next build or `migrate.py` records them. A recorded change whose pack
`kb.toml` does not name stops everything. What fails puts `kb.toml` back as it was.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from gungye_wiki.application.migrate_uc import apply_pending_migrations, migrate_rows
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.pack_schema import Pack, lint_pack
from gungye_wiki.domain.pack_steps import numbered
from gungye_wiki.ports.protocols import Clock, DumpCodec, RowChecker, WorkspaceFS


@dataclass(frozen=True)
class PackAdded:
    error: str = ""
    lowered: dict[str, int] = field(default_factory=dict)  # node type -> confirmed nodes that need a new review
    applied: tuple[str, ...] = ()  # numbers of the changes that were recorded
    written: bool = False


def _lowered(before: Rows, after: Rows) -> dict[str, int]:
    was = {n["id"]: n["confidence"] for n in before.table("node")}
    return dict(Counter(str(n["type"]) for n in after.table("node") if n["confidence"] == "heuristic" and was.get(n["id"], "heuristic") != "heuristic"))


def add_pack(
    fs: WorkspaceFS, codec: DumpCodec, clock: Clock, *, kb_dir: str, dump_dir: str, merged: Pack, renamed: Callable[[str], str], apply: bool = False,
) -> PackAdded:
    """`merged` is the pack of the KB with the new one, `renamed` gives `kb.toml` with all of them.

    Without `apply` it stops before writing when nodes would lose their confirmed state.
    """
    if wrong := lint_pack(merged):
        return PackAdded("; ".join(wrong))
    config = fs.join_path(kb_dir, "kb.toml")
    with codec.locked(dump_dir):  # nobody writes between what is looked at here and the changes that follow
        with codec.look(dump_dir) as look:
            rows, mark = look.everything(), look.mark()
        after, status = migrate_rows(rows, merged, clock.now().isoformat())
        if not status.ok:
            return PackAdded("; ".join(status.errors))
        if refused := codec.screen(after, rows)[1]:
            return PackAdded("; ".join(r.format() for r in refused))
        lowered = _lowered(rows, after)
        try:
            before = fs.read_kept(kb_dir, "kb.toml")
            text = renamed(before)
        except ValueError as exc:
            return PackAdded(str(exc))
        if lowered and not apply:
            return PackAdded(lowered=lowered)
        fs.replace_text(config, text)
        try:
            done = apply_pending_migrations(codec, clock, dump_dir, merged, (rows, mark))
        except Exception as exc:
            _put_back(fs, config, before, str(exc))
            raise
        if not done.ok:
            why = "; ".join([*done.errors, *(r.format() for r in done.refused)])
            _put_back(fs, config, before, why)
            return PackAdded(why, lowered)
    return PackAdded(lowered=lowered, applied=tuple(done.applied), written=True)


def _put_back(fs: WorkspaceFS, config: str, before: str, why: str) -> None:
    try:
        fs.replace_text(config, before)
    except OSError as exc:
        raise ValueError(f"{why}. kb.toml names the new pack already and could not be put back ({exc}); migrate.py records its changes") from exc


@dataclass(frozen=True)
class PackRemoved:
    error: str = ""
    in_use: tuple[str, ...] = ()  # what the other packs do not know


def remove_pack(
    fs: WorkspaceFS, codec: DumpCodec, check_rows: RowChecker, *, kb_dir: str, dump_dir: str, now: Pack, rest: Pack, name: str, renamed: Callable[[str], str],
) -> PackRemoved:
    """`now` is the pack of the KB and `rest` the same without the pack `name`. Its words stay, they belong to the KB."""
    if wrong := lint_pack(rest):
        return PackRemoved("; ".join(wrong))
    config = fs.join_path(kb_dir, "kb.toml")
    with codec.change(dump_dir) as unit:
        rows = unit.everything()
        known = set(check_rows(rows, now))
        if in_use := [e for e in check_rows(rows, rest) if e not in known]:
            return PackRemoved(in_use=tuple(in_use))
        gone = {number for number, (part, _) in numbered(now, rows.table("schema_migration")).items() if part.name == name}
        try:
            text = renamed(fs.read_kept(kb_dir, "kb.toml"))
        except ValueError as exc:
            return PackRemoved(str(exc))
        unit.take("schema_migration", [(number,) for number in gone])
        unit.keep()
        fs.replace_text(config, text)
    return PackRemoved()
