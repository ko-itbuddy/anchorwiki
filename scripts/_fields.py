"""The step of map.py that stores the items of the bodies which may carry a followed value."""

from __future__ import annotations

import sys
from collections.abc import Mapping

from gungye_wiki.application.fields_uc import draw_fields
from gungye_wiki.domain.told import one_line
from gungye_wiki.ports.lsp import Servers
from scripts._wiring import KBContext, make_definition_reader, make_evidence_adapters, make_vcs_by_kind, report_refused


def draw_fields_into_kb(
    ctx: KBContext, dry_run: bool, full: bool, servers: Servers | None, pinned: Mapping[str, str], leave: Mapping[str, str] | None = None,
    failed: list[tuple[str, str]] | None = None,
) -> int:
    """Silent where no column is followed. Every source on the way is read, whatever source the run was asked for."""
    failed = [] if failed is None else failed

    def reader():
        from gungye_wiki.adapters.route_map.bodies import DeclaredBodies

        return DeclaredBodies(servers)

    from gungye_wiki.adapters.route_map.commit_tree import CommitSourceTree

    vcs = make_vcs_by_kind()["code"]
    done = draw_fields(
        ctx.fs, ctx.codec, ctx.pack, ctx.check_rows, vcs, make_evidence_adapters(ctx.kb_dir)["code"], lambda given: CommitSourceTree(vcs, given), reader,
        make_definition_reader().definitions, servers=servers,
        kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), follow=ctx.cfg.follow, pinned=pinned, full=full, dry_run=dry_run, leave=leave)
    if done.lacks:
        print(one_line(f"NOTE fields the items of requests and answers are left out: the pack of this KB does not know {', '.join(done.lacks)}. "
                       "To have them, take [types.field], [rels.same_value] and the reasons that begin with field- over from packs/code-repo/types.toml, "
                       'and "field" of [kinds.code] in its evidence.toml; then run map.py again'))
        return 0
    if done.silent:
        return 0
    failed += [("", f"fields: {error}") for error in done.errors]
    failed += [(r.source, r.format()) for r in done.refused]
    for error in done.errors:
        print(one_line(f"FAIL fields {error}"), file=sys.stderr)
    if not done.ok:
        return 1
    for name, why in done.left.items():
        print(one_line(f"WARN fields {name}: {why}; its stored items were left as they are"), file=sys.stderr)
    for name in done.unknown:
        print(one_line(f"NOTE fields {name!r} is followed in kb.toml ([values] follow), but no body that was read has this item; the column that leads to it has to be followed too"), file=sys.stderr)
    if done.without_file:
        print(one_line(f"NOTE fields left out, because these ids name no file: {', '.join(done.without_file)}. Their rows stay as they are; the id of a function "
                       "in the code looks like fn.<source>/<file>::<name>"))
    if not done.whole:
        print("WARN fields the way of the value was given up at its limit: more routes and requests may carry it", file=sys.stderr)
    print(f"ok fields{' (dry run, nothing written)' if dry_run else ''}{' unchanged' if done.unchanged else ''} routes={done.routes} requests={done.requests}"
          f" fields={done.fields} same_value={done.pairs} uses={done.uses} open={done.open} deleted={len(done.deleted)} lowered={len(done.lowered)}")
    if dry_run:
        print("  a dry run goes by the uses of the value that are stored already")
    return report_refused(done.refused)
