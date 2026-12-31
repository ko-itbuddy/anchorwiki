"""The step of map.py that stores which code draws which stored screen."""

from __future__ import annotations

import sys
from collections.abc import Mapping

from gungye_wiki.application.draws_uc import draw_screens
from gungye_wiki.domain.told import one_line
from scripts._wiring import KBContext, make_evidence_adapters, make_vcs_by_kind, report_refused

_NAMED = 10  # screens to choose for that one run names


def draw_screens_into_kb(
    ctx: KBContext, only: list[str], dry_run: bool, full: bool, leave: Mapping[str, str] | None = None,
    failed: list[tuple[str, str]] | None = None,
) -> int:
    """Silent when no screen is stored or no code states anything. `full` changes nothing: it is always read whole."""
    failed = [] if failed is None else failed
    from gungye_wiki.adapters.figma_connect import FigmaConnectReader
    from gungye_wiki.adapters.route_map.commit_tree import CommitSourceTree

    vcs = make_vcs_by_kind()["code"]
    done = draw_screens(
        ctx.fs, ctx.codec, ctx.pack, ctx.check_rows, vcs, make_evidence_adapters(ctx.kb_dir)["code"],
        lambda pinned: CommitSourceTree(vcs, pinned), FigmaConnectReader(),
        kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), only=only, leave=leave, dry_run=dry_run,
    )
    if done.silent:
        return 0
    failed += [(name, f"screens: {why}") for name, why in done.failed.items()]
    failed += [("", f"screens: {error}") for error in done.errors]
    failed += [(r.source, r.format()) for r in done.refused]
    for name, why in done.failed.items():
        print(one_line(f"FAIL screens {name}: {why}; its stored rows were left as they are"), file=sys.stderr)
    for error in done.errors:
        print(one_line(f"FAIL screens {error}"), file=sys.stderr)
    if not done.ok:
        return 1
    for path, why in done.unread:
        print(one_line(f"WARN screens {path}: {why}; what it states is not known"), file=sys.stderr)
    print(
        f"{'ok' if not done.failed else 'FAIL'} screens{' (dry run, nothing written)' if dry_run else ''}"
        f" statements={done.statements} drawn={done.pairs} written_by_hand={done.by_hand} without_a_pair={len(done.left)}"
        f" deleted={len(done.deleted)} lowered={len(done.lowered)} refused={len(done.refused)}"
    )
    for said, why in done.left:
        there = f" ({said.address[0]} node {said.address[1]})" if said.address else ""
        print(one_line(f"  open {said.place} {said.name or 'figma.connect'}: {why}{there}"))
    for view, code in done.facts.joined.items():
        print(one_line(f"  joined {view} <- {code.code}: {', '.join(f'{f.kind} «{f.words}»' for f in code.facts)}"))
    waiting = {view: among for view, among in done.facts.open.items() if among}
    if done.facts.joined or done.facts.open:
        print(
            f"  screens by facts: joined={len(done.facts.joined)} to_choose={len(waiting)}"
            f" without_code={len(done.facts.open) - len(waiting)} files_with_titles_and_no_screen={len(done.facts.without_screen)}"
        )
    for view, among in list(waiting.items())[:_NAMED]:
        print(one_line(f"  to choose {view}: {', '.join(c.code for c in among)}"))
    if len(waiting) > _NAMED:
        print(f"  {len(waiting) - _NAMED} more: map.py --gaps --fillable --reason screen-ambiguous")
    for label, items in (("deleted", done.deleted), ("lowered", done.lowered)):
        for item in items:
            print(one_line(f"  {label} {item}"))
    return max(report_refused(done.refused), 1 if done.failed else 0)
