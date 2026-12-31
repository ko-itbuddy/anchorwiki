"""CLI: uv run scripts/query.py [--kb FOLDER|NAME] [--plan plan.json] ["question"]"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from dataclasses import replace
from typing import Any
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("query", packages=True)  # before an import that such a Python cannot do

from kagkit.adapters.cache.passing_folder import passing_folder  # noqa: E402
from kagkit.adapters.store.bigram import match_expr  # noqa: E402
from kagkit.adapters.vcs.running_branch import files_on  # noqa: E402
from kagkit.application.answer_uc import _of_originals, _of_others, _of_rows, _packet, beside_the_text  # noqa: E402
from kagkit.application.linked_uc import linked_evidence  # noqa: E402
from kagkit.application.missed_uc import note_missed  # noqa: E402
from kagkit.application.missing_text_uc import missing_texts  # noqa: E402
from kagkit.application.running_uc import beside_of  # noqa: E402
from kagkit.application.sources import all_but, own_sources  # noqa: E402
from kagkit.application.view_uc import (  # noqa: E402
    CheckedView,
    ViewQuery,
    open_view,
    query_view,
    refresh_stamp,
    unindexed_documents,
    unindexed_in_scope,
)
from kagkit.application.words_first_uc import subject_text  # noqa: E402
from kagkit.domain.alignment import content_words  # noqa: E402
from kagkit.domain.answer_lines import result_warnings  # noqa: E402
from kagkit.domain.answer_schema import with_fields  # noqa: E402
from kagkit.domain.filters import FilterError, Page  # noqa: E402
from kagkit.domain.found_rows import NOTHING, QueryOutcome  # noqa: E402
from kagkit.domain.freshness import sync_mode_of  # noqa: E402
from kagkit.domain.logical_form import QueryPlan  # noqa: E402
from kagkit.domain.pack_schema import Pack  # noqa: E402
from kagkit.domain.redaction import mask_tree, mask_values  # noqa: E402
from kagkit.domain.shown_groups import list_text  # noqa: E402
from kagkit.domain.steps import count, step  # noqa: E402
from kagkit.domain.writer_rules import attrs_of  # noqa: E402
from kagkit.ports.protocols import EvidenceAdapter  # noqa: E402
from scripts._filters import (  # noqa: E402
    add_filter_options,
    add_relations_option,
    as_of_today,
    deleted_of,
    deleted_text,
    groups_of,
    plan_of,
    search_of,
    wants_deleted,
)
from scripts._values import asked_values  # noqa: E402
from scripts._wiring import (  # noqa: E402
    KBContext,
    add_kb_option,
    cache_or_none,
    closes_snapshots,
    load_kb_context,
    make_evidence_adapters,
    make_history,
    make_vcs_by_kind,
    make_view,
    originals_of,
    with_fetch_line,
)


def _options() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Query KB with deterministic logical-form plans.")
    parser.add_argument("question", nargs="?", default=None, help="Question text")
    parser.add_argument("--plan", default=None, help="Path to logical-form JSON plan")
    add_kb_option(parser, may_default=True)
    parser.add_argument("--no-align", action="store_true", help="Disable term alignment expansion")
    parser.add_argument("--sync", default=None, choices=["manual", "auto", "always"], help="Run static sync before querying")
    parser.add_argument("--offline", action="store_true", help="Read already-fetched remote branches without contacting their servers")
    parser.add_argument("--include-stale", action="store_true", help="List changed/gone items in the results, labelled")
    parser.add_argument("--include-refuted", action="store_true", help="List what review refuted in the results, marked [refuted]")
    parser.add_argument("--global", dest="wide", action="store_true", help="For a question about a whole subject: list the places it touches, found by --global-sql and by the calculated groups (kb.toml: grouper)")
    parser.add_argument("--quick", action="store_true", help="List the places that the words of the question lead to, with the words that the word tables of the wiki add, and print all of them for a SELECT; with --global: both searches in one list")
    parser.add_argument("--global-words", metavar="W[,W]", default=None, help="With --global: words of the subject as the code writes them, for the groups")
    parser.add_argument("--json", action="store_true", help="Return JSON items with fields and a next_page cursor for --after")
    parser.add_argument("--global-sql", metavar="FILE", default=None, help="With --global: a file holding one read-only SELECT whose first column holds node ids, best first; tables node(id, type, label, summary, attrs_json), edge(src, rel, dst), node_fts joined through node_fts_key(docid, id)")
    from scripts.answer import add_topic_options

    add_topic_options(parser)
    add_relations_option(parser)
    add_filter_options(parser)
    return parser


def _print_reading(ctx: KBContext) -> None:
    age, unread = ctx.age()
    if age:
        print(f"read: {age}")
    if unread:
        print(f"not read: {unread}")


def _print_found(ctx: KBContext, view: CheckedView, res: QueryOutcome) -> int:
    """What a search found, and behind it what was left out and where else to look."""
    if not res.ok:
        for err in res.errors:
            print(f"FAIL query {with_fetch_line(err, ctx.kb_dir)}", file=sys.stderr)
        return res.exit_code
    print(res.rendered_text)
    for line in beside_the_text(view, res, ctx.folders, originals_of(ctx.folders)):
        print(line)
    _print_reading(ctx)
    if res.result == NOTHING and not res.filtered:  # a filter that leaves nothing is no gap in the KB
        try:
            if kept := note_missed(ctx.fs, ctx.clock, ctx.cfg, str(ctx.kb_dir), res.question):
                print(f"kept this question in {kept} on this machine (kb.toml: missed)")
        except OSError as exc:  # a KB folder that cannot be written still answers
            print(f"WARN query the question was not kept in the missed list: {exc}", file=sys.stderr)
    return 0


def _print_view_query(ctx: KBContext, view: CheckedView, found: ViewQuery, unindexed: tuple[str, ...]) -> int:
    res = found.outcome
    if res.ok and unindexed:
        has_any = res.result != NOTHING or bool(found.relations or found.breaks or found.values) or any(
            v.get("items") or v.get("edges") or v.get("chunk_hits") for v in res.bundle.values()
        )
        notice = unindexed_documents(unindexed, str(ctx.kb_dir))
        if not has_any:
            print(f"FAIL query {notice}", file=sys.stderr)
            return 1
        print(notice)
    return _print_found(ctx, view, res)



def _item_page(found: ViewQuery, page: Page, slice_rows: bool) -> tuple[list[dict[str, Any]], int, str | None]:
    outcome = found.outcome
    rows = {str(row["id"]): row for part in outcome.bundle.values()
            if part.get("kind") in ("nodes", "graph")
            for row in part.get("items", ()) if "attrs_json" in row and "id" in row}
    if not slice_rows:
        filtered = outcome.filtered[-1] if outcome.filtered else None
        return list(rows.values()), filtered.matched if filtered else len(rows), (filtered.next or None) if filtered else None
    ids = list(rows)
    if page.after and page.after not in rows:
        raise FilterError(f"--after {page.after!r}: start again without --after")
    start = ids.index(page.after) + 1 if page.after else 0
    shown = ids[start : start + page.limit]
    following = shown[-1] if shown and start + len(shown) < len(ids) else None
    return [rows[key] for key in shown], len(ids), following


def _question_truncated(outcome: QueryOutcome, cap: int, total: int) -> bool:
    """A capped question page counts the available candidates."""
    return bool(outcome.left_out or outcome.called_left_out or outcome.edges_left_out or total >= cap)


def _print_json(
    ctx: KBContext, view: CheckedView, found: ViewQuery, page: Page, slice_rows: bool, unindexed: tuple[str, ...],
    adapters: dict[str, EvidenceAdapter], fetched: list[str], mode: str, *, question_search: bool,
) -> int:
    outcome = found.outcome
    if not outcome.ok:
        for err in outcome.errors:
            print(f"FAIL query {with_fetch_line(err, ctx.kb_dir)}", file=sys.stderr)
        return outcome.exit_code
    try:
        rows, total, following = _item_page(found, page, slice_rows)
    except FilterError as exc:
        print(f"FAIL query {mask_values(str(exc))}", file=sys.stderr)
        return 2
    if unindexed:
        notice = unindexed_documents(unindexed, str(ctx.kb_dir))
        empty = outcome.result == NOTHING and not (found.relations or found.breaks or found.values)
        print(notice, file=sys.stderr)
        if empty:
            return 1
    sources = own_sources(found.store.load_all(without=all_but("source")).table("source"))
    packet, cited = _packet(
        fs=ctx.fs, codec=ctx.codec, clock=ctx.clock, pack=ctx.pack, evidence_adapters=adapters, view=view,
        result=found, sources=sources, kb_label=ctx.kb_dir.name, kb_dir=str(ctx.kb_dir),
        dump_dir=str(ctx.dump_dir), fetched=fetched, sync_mode=mode, unverified_badge="미확인", peers=ctx.peers, files_on=files_on,
    )
    facts = with_fields(packet.facts, outcome.bundle)
    items = []
    for row in rows:
        items.append({key: row[key] for key in ("id", "type", "label", "summary", "confidence") if key in row}
                     | {"fields": attrs_of(row)})
    kept = {row["id"] for row in rows}
    links, more = linked_evidence(content_words(outcome.question), view.links, list(kept),
                                  ctx.folders, originals_of(ctx.folders), view.by_person)
    warnings = [*result_warnings(outcome), *_of_others(view, links, outcome.result),
                *_of_rows(view, found, packet, cited, False), *_of_originals(found, ())]
    packet = replace(
        packet, facts=tuple(f for f in facts if f.id in kept or f.node_type == "chunk"),
        filter=tuple(f.to_dict() for f in outcome.filtered), result=outcome.result,
        beside=found.beside, links=tuple(links), links_left_out=more,
        missing=tuple(outcome.missing), stands=tuple(outcome.stands), near=tuple(outcome.near),
        left_out=outcome.left_out, edges_left_out=outcome.edges_left_out, leads_left_out=outcome.leads_left_out,
        relations=tuple(found.relations), breaks=tuple(found.breaks), values=tuple(found.values),
        warnings=tuple(dict.fromkeys(warnings)),
    )
    result = packet.to_dict() | {"items": mask_tree(items), "total_count": total, "next_page": following}
    if question_search:
        result["truncated"] = _question_truncated(outcome, ctx.pack.max_rows, total)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _print_wide_query(ctx: KBContext, said: str | None, unindexed: tuple[str, ...]) -> int:
    if unindexed:
        notice = unindexed_documents(unindexed, str(ctx.kb_dir))
        if not said or any(line.startswith(("RESULT nothing", "RESULT: nothing")) for line in said.splitlines()):
            print(f"FAIL query {notice}", file=sys.stderr)
            return 1
        print(notice)
    if said is not None:
        print(said)
    _print_reading(ctx)
    return 0


def _as_answer(args: argparse.Namespace, argv: list[str]) -> int:
    """Use the answer renderers for topics and specialized lists."""
    if args.wide or args.quick or args.global_words or args.global_sql:
        flag = "--json" if args.json else "--topic"
        print(f"FAIL query {flag} does not go with --global or --quick: their lists of places are text only", file=sys.stderr)
        return 2
    from scripts import answer

    return answer.main(["--format=json" if one == "--json" else one for one in argv])


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = _options()
    args = parser.parse_args(argv)
    if args.question:  # text copied on macOS can hold Korean syllables in pieces
        args.question = unicodedata.normalize("NFC", args.question)
        count("question", len(args.question))
    if args.select is not None and not args.topic:
        parser.error("--select requires --topic")
    if args.offline and args.sync not in (None, "manual"):
        parser.error("--offline can only be combined with --sync manual")
    return args


def _question_inputs(args: argparse.Namespace, pack: Pack) -> tuple[QueryPlan | None, str | None]:
    try:
        plan = plan_of(args, pack)
    except Exception as exc:  # noqa: BLE001
        raise FilterError(f"invalid plan: {exc}") from exc
    try:
        sql = None if args.global_sql is None else Path(args.global_sql).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise FilterError(f"--global-sql names a file that cannot be read: {exc}") from exc
    return plan, sql


@closes_snapshots("query")
def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.topic or args.json and (args.wide or args.quick or args.group_of is not None or wants_deleted(args)):
        return _as_answer(args, sys.argv[1:] if argv is None else argv)

    if args.json:
        args.fmt = "json"
    offline = args.offline or args.sync == "manual"
    try:
        ctx = load_kb_context(args.kb, offline=offline, document_query=not wants_deleted(args))
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL query {exc}", file=sys.stderr)
        return 1

    if ctx.snapshotted and args.sync == "manual" and not args.offline and ctx.cfg.store_doc_passages:
        print("FAIL query --sync manual cannot skip the re-check of git sources with an origin", file=sys.stderr)
        return 2

    if args.kb.why not in ("", "--kb"):
        print(f"KB: {args.kb.label} ({args.kb.why})", file=sys.stderr if args.json else sys.stdout)

    try:
        if wants_deleted(args):
            print(deleted_text(deleted_of(args, ctx), args, ctx))
            return 0
        listing, wide, where, page = search_of(args, ctx)
        plan, sql = _question_inputs(args, ctx.pack)
    except FilterError as exc:
        print(f"FAIL query {mask_values(str(exc))}", file=sys.stderr)
        return 2

    adapters = make_evidence_adapters(ctx.kb_dir, offline=offline)
    vcs_by_kind = make_vcs_by_kind(offline=offline)
    history = make_history()
    mode = sync_mode_of("manual" if offline else args.sync, "manual", bool(ctx.snapshotted) and not offline)
    with step("check"):
        fetched, errors = refresh_stamp(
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
                latest_sources=ctx.snapshotted, history=history.offline_reader() if offline else history, peers=ctx.peers,
                include_refuted=args.include_refuted or "refuted" in where.reviewed,  # otherwise no refuted row is in the view
            )
        if view is None:
            for err in errors:
                print(f"FAIL query {err}", file=sys.stderr)
            return 1
        old_after = args.after
        if not as_of_today(args, ctx, view):
            return 2 if args.json else 0
        if page and old_after != args.after:
            page = replace(page, after=args.after)
        if listing:
            try:
                print(list_text(groups_of(args, ctx, view)))
            except FilterError as exc:
                print(f"FAIL query {mask_values(str(exc))}", file=sys.stderr)
                return 2
            return 0
        if missing := missing_texts(ctx.codec, str(ctx.dump_dir), where.sources):
            print(missing.sentence(str(ctx.kb_dir)), file=sys.stderr if args.json else sys.stdout)
        unindexed = unindexed_in_scope(view, where.sources)
        if wide:
            try:
                said = subject_text(
                    view, ctx.pack, ctx.cfg.grouper, args.question, (args.global_words or "").replace(",", " ").split(), sql, match_expr,
                    wide=args.wide, quick=args.quick, include_stale=args.include_stale, limit=args.limit or 20,
                    beside=beside_of(view.full, ctx.fs, str(ctx.kb_dir), ctx.pack, files_on),
                    where=where,
                )
            except FilterError as exc:
                print(f"FAIL query {mask_values(str(exc))}", file=sys.stderr)
                return 2
            return _print_wide_query(ctx, said, unindexed)
        requested = page or Page(limit=min(20, ctx.pack.max_rows))
        question_search = args.json and plan is None and bool(args.question)
        search_page = requested if args.json and plan is None else page
        if question_search:
            search_page = replace(requested, limit=ctx.pack.max_rows, after="")
        with step("search"):
            found = query_view(
                ctx.fs, ctx.codec, ctx.clock, ctx.pack, adapters, view,
                kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), include_stale=args.include_stale,
                question=args.question, plan=plan, use_alignment=not args.no_align, cache=cache_or_none(ctx.cfg.cache), with_dates=True,
                where=where, page=search_page, grouper=ctx.cfg.grouper, files_on=files_on, values=lambda: asked_values(ctx),
            )
        if args.json:
            return _print_json(ctx, view, found, requested, question_search or plan is not None,
                               unindexed, adapters, fetched, mode, question_search=question_search)
    return _print_view_query(ctx, view, found, unindexed)


if __name__ == "__main__":
    raise SystemExit(main())
