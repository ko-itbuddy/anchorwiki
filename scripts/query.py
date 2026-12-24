"""CLI: uv run scripts/query.py [--kb FOLDER|NAME] [--plan plan.json] ["question"]"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("query")  # before an import that such a Python cannot do

from kagkit.adapters.cache.passing_folder import passing_folder  # noqa: E402
from kagkit.adapters.store.bigram import match_expr  # noqa: E402
from kagkit.application.links_uc import ONLY_THERE, links_for  # noqa: E402
from kagkit.application.missed_uc import note_missed  # noqa: E402
from kagkit.application.query_uc import NOTHING  # noqa: E402
from kagkit.application.view_uc import open_view, query_view, refresh_stamp  # noqa: E402
from kagkit.application.wide_uc import search_wide, wide_text  # noqa: E402
from kagkit.application.words_first_uc import quick_text, search_words  # noqa: E402
from kagkit.domain.steps import count, step  # noqa: E402
from kagkit.domain.alignment import content_words  # noqa: E402
from kagkit.domain.filters import FilterError  # noqa: E402
from kagkit.domain.grouping import GROUPS  # noqa: E402
from kagkit.domain.links import render_links  # noqa: E402
from kagkit.domain.logical_form import parse_plan  # noqa: E402
from kagkit.domain.shown_groups import list_text  # noqa: E402
from scripts._filters import add_filter_options, as_of_today, deleted_of, deleted_text, groups_of, page_of, wants_deleted, wants_groups, wants_wide, where_of  # noqa: E402
from scripts._wiring import (  # noqa: E402
    add_kb_option,
    closes_snapshots,
    load_kb_context,
    make_cache,
    make_evidence_adapters,
    make_history,
    make_vcs_by_kind,
    make_view,
    originals_of,
    with_fetch_line,
)


@closes_snapshots("query")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Query KB with deterministic logical-form plans.")
    parser.add_argument("question", nargs="?", default=None, help="Question text")
    parser.add_argument("--plan", default=None, help="Path to logical-form JSON plan")
    add_kb_option(parser, may_default=True)
    parser.add_argument("--no-align", action="store_true", help="Disable term alignment expansion")
    parser.add_argument("--sync", default=None, choices=["manual", "auto", "always"], help="Run static sync before querying")
    parser.add_argument("--include-stale", action="store_true", help="List changed/gone items in the results, labelled")
    parser.add_argument("--include-refuted", action="store_true", help="List what review refuted in the results, marked [refuted]")
    parser.add_argument("--global", dest="wide", action="store_true", help="For a question about a whole subject: list the places it touches, found by --global-sql and by the calculated groups (kb.toml: grouper)")
    parser.add_argument("--quick", action="store_true", help="List the places that the words of the question lead to, with the words that the word tables of the wiki add, and print all of them for a SELECT; with --global: both searches in one list")
    parser.add_argument("--global-words", metavar="W[,W]", default=None, help="With --global: words of the subject as the code writes them, for the groups")
    parser.add_argument("--global-sql", metavar="FILE", default=None, help="With --global: a file holding one read-only SELECT whose first column holds node ids, best first; tables node(id, type, label, summary, attrs_json), edge(src, rel, dst), node_fts joined through node_fts_key(docid, id)")
    add_filter_options(parser)
    args = parser.parse_args(argv)
    if args.question:  # text copied on macOS can hold Korean syllables in pieces
        args.question = unicodedata.normalize("NFC", args.question)
        count("question", len(args.question))

    try:
        ctx = load_kb_context(args.kb)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL query {exc}", file=sys.stderr)
        return 1

    if ctx.snapshotted and args.sync == "manual":
        print("FAIL query --sync manual cannot skip the re-check of git sources with an origin", file=sys.stderr)
        return 2
    sync_arg = "always" if ctx.snapshotted else (args.sync or "manual")

    if args.kb.why not in ("", "--kb"):
        print(f"KB: {args.kb.label} ({args.kb.why})")

    try:
        if wants_deleted(args):
            print(deleted_text(deleted_of(args, ctx), args, ctx))
            return 0
        listing = wants_groups(args)
        wide = wants_wide(args, ctx)
        where = where_of(args, ctx.pack, ctx.cfg.timezone, ctx.clock.now())
        page = None if listing or wide else page_of(args, ctx.pack, where)
        if not listing and not args.question and not args.plan and not where:
            raise FilterError("without a question a filter is needed, such as --type")
    except FilterError as exc:
        print(f"FAIL query {exc}", file=sys.stderr)
        return 2
    include_refuted = args.include_refuted or "refuted" in where.reviewed  # otherwise no refuted row is in the view

    plan = None
    if args.plan:
        try:
            plan_data = json.loads(Path(args.plan).read_text(encoding="utf-8"))
            plan = parse_plan(plan_data, max_steps=ctx.pack.max_steps)
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL query invalid plan: {exc}", file=sys.stderr)
            return 2

    sql = None
    if args.global_sql is not None:
        try:
            sql = Path(args.global_sql).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            print(f"FAIL query --global-sql names a file that cannot be read: {exc}", file=sys.stderr)
            return 2

    cache = None
    try:
        cache = make_cache(ctx.cfg.cache)
    except Exception:  # noqa: BLE001
        cache = None

    adapters = make_evidence_adapters(ctx.kb_dir)
    vcs_by_kind = make_vcs_by_kind()
    mode = "auto_before_io" if sync_arg == "auto" else sync_arg
    with step("check"):
        _, errors = refresh_stamp(
            ctx.fs, ctx.codec, ctx.clock, vcs_by_kind,
            kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), mode=mode, ttl_seconds=1800,
        )
    if errors:
        for err in errors:
            print(f"FAIL query sync {err}", file=sys.stderr)
        return 1
    with passing_folder("kag-view-") as view_dir:
        stores, view_cache, notes = make_view(ctx.cfg, ctx.kb_dir, view_dir)
        with step("read"):
            view, errors = open_view(
                ctx.fs, ctx.codec, ctx.clock, ctx.pack, vcs_by_kind, adapters,
                kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), stores=stores, notes=notes, cache=view_cache,
                latest_sources=ctx.snapshotted, history=make_history(), include_refuted=include_refuted, peers=ctx.peers,
            )
        if view is None:
            for err in errors:
                print(f"FAIL query {err}", file=sys.stderr)
            return 1
        if not as_of_today(args, ctx, view):
            return 0
        page = page and page_of(args, ctx.pack, where)
        if listing:
            try:
                print(list_text(groups_of(args, ctx, view)))
            except FilterError as exc:
                print(f"FAIL query {exc}", file=sys.stderr)
                return 2
            return 0
        if wide:
            words = (args.global_words or "").replace(",", " ").split()
            limit = args.limit or 20
            engine = args.wide and not (args.quick and GROUPS not in ctx.pack.rels)
            note = "--global was not asked: the pack of this KB has no calculated groups" if args.wide and not engine else ""
            found = None
            try:
                if engine:
                    found = search_wide(view, ctx.pack, ctx.cfg.grouper, args.question, words, sql, include_stale=args.include_stale, limit=limit)
            except FilterError as exc:
                if not args.quick:
                    print(f"FAIL query {exc}", file=sys.stderr)
                    return 2
                note = f"--global gave no answer: {exc}"  # the words have theirs all the same
            if args.quick:
                quick = search_words(view, ctx.pack, args.question, words, match_expr, include_stale=args.include_stale)
                print(quick_text(view.full, quick, limit, found, note))
            elif found:
                print(wide_text(found))
            age, unread = ctx.age()
            if age:
                print(f"read: {age}")
            if unread:
                print(f"not read: {unread}")
            return 0
        with step("search"):
            res = query_view(
                ctx.fs, ctx.codec, ctx.clock, ctx.pack, adapters, view,
                kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), include_stale=args.include_stale,
                question=args.question, plan=plan, use_alignment=not args.no_align, cache=cache, with_dates=True, where=where, page=page, grouper=ctx.cfg.grouper,
            ).outcome
    if not res.ok:
        for err in res.errors:
            print(f"FAIL query {with_fetch_line(err, ctx.kb_dir)}", file=sys.stderr)
        return res.exit_code
    print(res.rendered_text)
    if view.left_out:
        print(f"left out: {view.left_out} row(s) that name another knowledge base or hold its content; check.py says which")
    if view.not_compared:
        print(f"not compared: {view.not_compared} knowledge base(s) of your list cannot be read, so a row may hold their content")
    listed = [str(n.get("id")) for v in res.bundle.values() if v.get("kind") in ("nodes", "graph") for n in v.get("items", [])]
    links, more = links_for(content_words(res.question), view.links, listed, ctx.folders, originals_of(ctx.folders), view.by_person)
    if links:
        print(f"[links] {len(links)} of {len(links) + more} item(s) in other knowledge bases; no facts of this one, and in no count")
        if res.result == NOTHING:
            print(ONLY_THERE)
        print("\n".join(render_links(links, more)))
    age, unread = ctx.age()
    if age:
        print(f"read: {age}")
    if unread:
        print(f"not read: {unread}")
    if res.result == NOTHING and not res.filtered:  # a filter that leaves nothing is no gap in the KB
        try:
            if kept := note_missed(ctx.fs, ctx.clock, ctx.cfg, str(ctx.kb_dir), res.question):
                print(f"kept this question in {kept} on this machine (kb.toml: missed)")
        except OSError as exc:  # a KB folder that cannot be written still answers
            print(f"WARN query the question was not kept in the missed list: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
