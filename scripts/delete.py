"""CLI: uv run scripts/delete.py ROW_KEY... --reason TEXT [--reinstates ID|none]... [--apply] [--kb DIR]
     uv run scripts/delete.py --purge ROW_KEY... [--apply] [--kb DIR]
     uv run scripts/delete.py --list [--limit N] [--kb DIR]

Shows what would go; --apply does it. `restore.py` brings a deleted row back, a purged one never.
--purge on a row that was restored takes only the text of its earlier deletions; the row stays."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("delete", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.adapters.cache.left_text import day_and_size, older_copies  # noqa: E402
from gungye_wiki.application.removal_uc import Removal, delete_rows, list_deletions, purge_rows  # noqa: E402
from gungye_wiki.domain.redaction import mask_values  # noqa: E402
from gungye_wiki.domain.row_time import shown  # noqa: E402
from gungye_wiki.domain.told import one_line, told  # noqa: E402
from scripts._copies import clear_copies  # noqa: E402
from scripts._wiring import (  # noqa: E402
    KBContext,
    add_kb_option,
    closes_snapshots,
    load_kb_context,
    make_records,
    named_row,
    named_rows,
    with_texts_to_build,
)

OUT_OF_REACH = (
    "Not reached: the history of git and every clone (only rewriting the history of every copy removes it there, and Gungye Wiki "
    "does not do that), what other computers keep of this KB until their next question, and copies of the folder."
)


def forget_copies(ctx: KBContext, built: bool) -> int:
    """Clears what this computer keeps of the KB beside its dumps; the store was built anew just before."""
    left = [f"{what} in the cache folder of this user" for what in clear_copies(ctx, always=True, former=True)[1]]
    if not built:
        left.append("the search database of this KB: run build.py")
    if left:
        print(f"FAIL delete the text may still be in {' and '.join(left)}", file=sys.stderr)
        return 1
    print("cleared on this computer: the dumps, the search database, the kept answers and the kept excerpts")
    return 0


def _name_backups(ctx: KBContext) -> None:
    """They hold what stood in the wiki then, and a purge deletes none of them."""
    if not (copies := older_copies(ctx.kb_dir)):
        return
    print(f"{len(copies)} backup(s) and recovery copies of an earlier state may still hold the text, and this command deletes none of them:")
    for path in copies:
        print(f"  {path} ({day_and_size(path)})")
    print("They are the only way back to the state before a migration or a repair. clear_old_text.py --backups-too asks a person whether they may go")


def tell(ctx: KBContext, done: Removal, name: str, words: tuple[str, str, str]) -> int:
    """Prints the outcome and, when something was written, builds the store. `words`: would, did, what hung on it."""
    if not done.ok:
        print(f"FAIL {name} {done.error}", file=sys.stderr)
        return 1
    for key in done.keys:
        print(f"{words[1] if done.applied else words[0]} {key}")
    for key in done.with_them:
        print(f"  {words[2]} {key}")
    if done.beside:
        print(f"  {words[2]} reviews {done.beside['review']}, places of evidence {done.beside['evidence']}, links to concepts {done.beside['node_concept']}")
    for key, why in done.behind.items():
        print(f"  stays deleted: {key} ({why})")
    for line in done.notes:
        print(f"  note {line}")
    for line in done.decisions:
        print(f"  decision {line}")
    if done.refused:
        print(f"FAIL {name} preview: nothing was written, and --apply would be refused: {done.refused}", file=sys.stderr)
        return 1
    if not done.applied:
        print(f"ok {name} preview: nothing was written; the same command with --apply does it")
        return 0
    ctx = with_texts_to_build(ctx)
    built = build_kb(ctx.codec, ctx.store, ctx.clock, str(ctx.dump_dir), ctx.pack, personal=ctx.cfg.personal)
    if not built.ok:
        print(f"FAIL {name} the rows are written, but the store was not built: {'; '.join(built.errors or [])}", file=sys.stderr)
        return 1
    print(f"ok {name} {len(done.keys)} written, store built")
    return 0


def _said(text: str) -> str:
    """What a row held, in a line of ours: it makes no line of its own and gives no grade."""
    return told(one_line(mask_values(text or "")))


def show_list(ctx: KBContext, limit: int) -> int:
    gone = list_deletions(ctx.codec, str(ctx.dump_dir), make_records(ctx.dump_dir))
    for one in gone[:limit]:
        label = ' "{}"'.format(_said(one.label).replace('"', "'")) if one.label else ""
        hung = f", {one.hung} rows with it" if one.hung else ""
        print(f"{shown(one.at)}  {_said(one.key)}{label}")
        print(f"    {one.state}{hung} | by {_said(one.who) or 'unknown or not committed yet'} | {_said(one.reason) or 'no reason is kept'}")
    more = f"; --limit {len(gone)} shows all" if len(gone) > limit else ""
    print(f"ok delete {min(limit, len(gone))} of {len(gone)} deletions, the newest first{more}")
    return 0


@closes_snapshots("delete")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Delete rows with all that hangs on them; they can be restored.")
    parser.add_argument("row_key", nargs="*", metavar="ROW_KEY", help="`node:<id>` or `edge:<src>|<rel>|<dst>`")
    parser.add_argument("--reason", default="", help="Why; it is kept with the deletion")
    parser.add_argument(
        "--reinstates", action="append", metavar="ID", help="A decision that is in force again by this, or `none`; the preview names them")
    parser.add_argument("--purge", action="store_true", help="Take the text that deletions hold out of the KB for good")
    parser.add_argument("--apply", action="store_true", help="Do it; without this only a preview")
    parser.add_argument("--list", action="store_true", help="Show what is deleted, when, by whom and why")
    parser.add_argument("--limit", type=int, default=20, metavar="N", help="With --list: at most N deletions (20)")
    add_kb_option(parser)
    args = parser.parse_args(argv)
    if args.list and (args.row_key or args.reason or args.reinstates or args.purge or args.apply):
        parser.error("--list takes only --limit and --kb")
    if args.limit < 1:
        parser.error("--limit is at least 1")
    if not args.list and not args.row_key:
        parser.error("name the rows to delete, or --list")
    if args.purge and (args.reason or args.reinstates):
        parser.error("--purge takes neither --reason nor --reinstates")

    try:
        ctx = load_kb_context(args.kb, sources="skip")
        if args.list:
            return show_list(ctx, args.limit)
        writes = ("delete.py", argv)
        if (keys := named_rows(ctx, args.row_key, writes)) is None:
            return 2
        args.row_key = keys
        if args.reinstates:
            decisions = [d if d == "none" else named_row(ctx, d, writes) for d in args.reinstates]
            if None in decisions:
                return 2
            args.reinstates = decisions
        if args.purge:
            done = purge_rows(ctx.codec, str(ctx.dump_dir), ctx.clock, args.row_key, apply=args.apply)
        else:
            done = delete_rows(
                ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.clock, args.row_key, reason=args.reason, reinstates=args.reinstates, apply=args.apply)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL delete {exc}", file=sys.stderr)
        return 1
    if args.purge:
        code = tell(ctx, done, "delete", ("would purge", "purged", "held with it:"))
        if done.applied:
            code = max(code, forget_copies(ctx, built=code == 0))
        if done.ok:
            _name_backups(ctx)
            print(OUT_OF_REACH)
        return code
    return tell(ctx, done, "delete", ("would delete", "deleted", "with it:"))


if __name__ == "__main__":
    raise SystemExit(main())
