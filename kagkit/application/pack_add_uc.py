"""Add a pack to a knowledge base that exists.

`kb.toml` is written first and the dumps last. A run that is stopped in between leaves a KB that opens: the
changes of the new pack are pending then, and the next build or `migrate.py` records them. The other way round
the dumps would name a pack that `kb.toml` does not have, and nothing could open the KB.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from kagkit.application.migrate_uc import apply_pending_migrations, check_migrations, migrate_rows
from kagkit.domain.model import Rows
from kagkit.domain.pack_schema import Pack, lint_pack
from kagkit.ports.protocols import Clock, DumpCodec, WorkspaceFS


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
    fs: WorkspaceFS, codec: DumpCodec, clock: Clock, *, kb_dir: str, dump_dir: str, now: Pack, merged: Pack, renamed: Callable[[str], str], apply: bool = False,
) -> PackAdded:
    """`now` is the pack of the KB, `merged` the same with the new one, `renamed` gives `kb.toml` with all of them.

    Without `apply` it stops before writing when nodes would lose their confirmed state.
    """
    if wrong := lint_pack(merged):
        return PackAdded("; ".join(wrong))
    config = fs.join_path(kb_dir, "kb.toml")
    with codec.locked(dump_dir):
        rows = codec.read(dump_dir)
        if open_ := check_migrations(rows, now):
            return PackAdded(f"first settle what the KB has now: {'; '.join(open_)}; `migrate.py` records pending changes")
        after, status = migrate_rows(rows, merged, clock.now().isoformat())
        if not status.ok:
            return PackAdded("; ".join(status.errors))
        if refused := codec.screen(after, rows)[1]:
            return PackAdded("; ".join(r.format() for r in refused))
        lowered = _lowered(rows, after)
        try:
            text = renamed(fs.read_text(config))
        except ValueError as exc:
            return PackAdded(str(exc))
        if lowered and not apply:
            return PackAdded(lowered=lowered)
        fs.write_text(config, text)
        done = apply_pending_migrations(codec, clock, dump_dir, merged)
    if not done.ok:
        return PackAdded(f"kb.toml names the new pack, its changes are not recorded yet: {'; '.join(done.errors)}", lowered, written=True)
    return PackAdded(lowered=lowered, applied=tuple(done.applied), written=True)

