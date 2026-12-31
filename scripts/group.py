"""CLI: uv run scripts/group.py [--dry-run | --status | --clear] [--json] [--timeout SECONDS] [--kb KB]"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("group", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.grouper.child import CHILD, TIME_LIMIT, ChildRun, answer  # noqa: E402
from gungye_wiki.application.group_uc import Grouped, clear_groups, run_grouping  # noqa: E402
from gungye_wiki.application.words_uc import add_words  # noqa: E402
from gungye_wiki.domain.grouping import NO_GROUPER, UnknownGrouper, group_search_terms, look  # noqa: E402
from gungye_wiki.domain.redaction import mask_values  # noqa: E402
from gungye_wiki.domain.row_time import times_of  # noqa: E402
from gungye_wiki.domain.told import in_text  # noqa: E402
from scripts._wiring import KBContext, add_kb_option, closes_snapshots, load_kb_context, make_grouper  # noqa: E402

NOTE = "calculated groups, not evidence"


def _seconds(text: str) -> float:
    if not 0 < (value := float(text)) < float("inf"):
        raise argparse.ArgumentTypeError("more than 0 seconds")
    return value


def _not_here(name: str) -> str:
    """Why this computer cannot run the algorithm; "" = it can. Loads it, runs nothing."""
    try:
        make_grouper(name)
    except (ValueError, ImportError) as exc:
        return str(exc)
    return ""


def _status(ctx: KBContext, as_json: bool) -> int:
    named = ctx.cfg.grouper
    missing, at = _not_here(named), None
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        rows = unit.everything()
        found = look(rows, ctx.pack, named)
        if found.made_from:
            at = times_of(rows, unit.times([found.made_from]), {found.made_from})[found.made_from]["updated_at"]
    if as_json:
        said: dict[str, Any] = {
            "named": named, "stored": found.stored, "grouper": found.name, "version": found.version,
            "groups": found.groups, "members": found.members, "calculated_at": at, "current": found.current,
            "why": [*found.broken, *found.old], "runs_here": not missing}
        print(json.dumps(said, ensure_ascii=False, indent=2))
        return 0
    if not found.stored:
        print(f"group: nothing is stored; kb.toml names {named!r}")
    else:
        print(f"group: {found.name}@{found.version or '?'}, {found.groups} group(s), {found.members} member(s), {at or 'time unknown'} | {NOTE}")
        state_now = "not the result of one run" if found.broken else "old" if found.old else "current"
        print("  " + "; ".join([state_now, *found.broken, *found.old]))
    if missing:
        print(f"  cannot be calculated on this computer: {missing}")
    return 0


def _tell(name: str, done: Grouped, dry_run: bool, as_json: bool) -> int:
    if as_json:
        print(json.dumps({"grouper": name, **vars(done)}, ensure_ascii=False, indent=2))
        return 0 if done.ok else 1
    if not done.ok:
        print(f"FAIL group {done.error}", file=sys.stderr)
        return 1
    how = "would be" if dry_run else "were"
    rows = f"{done.added} row(s) {how} written, {done.removed} removed" if done.added or done.removed else "nothing to change"
    if name:
        given = f"{done.nodes} node(s) and {done.edges} relation(s)"
        print(f"ok group {name}@{done.version}: {done.groups} group(s), {done.members} member(s) from {given}; {rows} | {NOTE}")
        if not done.nodes:
            print("note group: no function, table or relation between them was checked by a tool or a review, so there was nothing to group"
                  + ("" if done.mapped else "; map.py draws such relations"))
    else:
        print(f"ok group clear: {rows}")
    if done.words:
        print(f"note group: re-check {len(done.words)} search word(s) from changed or removed groups; {how} taken out: "
              f"{in_text(mask_values(', '.join(done.words)))}")
    if done.renamed:
        shown = ", ".join(f"{old} -> {new}" for old, new in done.renamed[:5])
        print(
            f"WARN group: {len(done.renamed)} group(s) kept their members and got a new key ({shown}); "
            "a key should stay when little changes", file=sys.stderr)
    if done.written:
        print("next: uv run scripts/build.py --kb <dir>")
    return 0


def _search_terms(ctx: KBContext, args: argparse.Namespace) -> int:
    if args.suggest:
        outcome = add_words(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows,
                            {args.term_for: args.suggest}, reason=args.reason, group_search=True)
        if not outcome.ok:
            for error in outcome.errors:
                print(f"FAIL group {error}", file=sys.stderr)
            return 1
        print(f"ok group: {outcome.words} new heuristic search word(s); run build.py, then review them")
        return 0
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        candidates = group_search_terms(unit.everything(), ctx.pack)
    if args.term_for and args.term_for not in candidates:
        raise ValueError(f"no such calculated group: {args.term_for}")
    shown = {args.term_for: candidates[args.term_for]} if args.term_for else candidates
    print(json.dumps(shown, ensure_ascii=False, indent=2))
    return 0


@closes_snapshots("group")
def main(argv: list[str] | None = None) -> int:
    given = sys.argv[1:] if argv is None else argv
    if given[:1] == [CHILD]:
        return answer(make_grouper, *given[1:4])
    parser = argparse.ArgumentParser(description="Calculate the groups that kb.toml asks for (grouper = \"...\", docs/grouper.md) and store them.")
    add_kb_option(parser)
    what = parser.add_mutually_exclusive_group()
    what.add_argument("--status", action="store_true", help="what is stored and whether it is current; runs no algorithm")
    what.add_argument("--clear", action="store_true", help="remove all stored groups")
    what.add_argument("--terms", action="store_true", help="show deterministic search term candidates as JSON")
    what.add_argument("--term-for", metavar="GROUP_ID", help="show candidates for a group or attach --suggest terms")
    parser.add_argument("--suggest", action="append", default=[], metavar="TERM", help="attach a heuristic term; repeat for more")
    parser.add_argument("--reason", default="", help="why a suggested term may belong to another concept too")
    parser.add_argument("--dry-run", action="store_true", help="show what would change, and write nothing")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--timeout", type=_seconds, default=TIME_LIMIT, metavar="SECONDS", help="for one run of the algorithm; it runs twice (default %(default)g)")
    args = parser.parse_args(given)
    if args.suggest and (not args.term_for or args.dry_run):
        parser.error("--suggest needs --term-for and writes terms; use --term-for alone to preview")
    if args.reason and not args.suggest:
        parser.error("--reason needs --suggest")

    try:
        ctx = load_kb_context(args.kb, sources="skip")
        if args.terms or args.term_for:
            return _search_terms(ctx, args)
        if args.status:
            return _status(ctx, args.json)
        if args.clear:
            return _tell("", clear_groups(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows, dry_run=args.dry_run), args.dry_run, args.json)
        name = ctx.cfg.grouper
        if name == NO_GROUPER:
            with ctx.codec.look(str(ctx.dump_dir)) as unit:
                kept = look(unit.everything(), ctx.pack, name).stored
            print('ok group: kb.toml names no algorithm (grouper = "none")' + ("; stored groups stay, --clear removes them" if kept else ""))
            return 0
        run = ChildRun(Path(__file__).resolve(), name, args.timeout)
        return _tell(name, run_grouping(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows, name, run, dry_run=args.dry_run), args.dry_run, args.json)
    except UnknownGrouper as exc:
        print(f"FAIL group {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError) as exc:
        print(f"FAIL group {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
