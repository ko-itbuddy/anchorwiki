"""CLI: uv run scripts/delete.py ROW_KEY... --reason TEXT [--reinstates ID|none]... [--apply] [--kb DIR]
     uv run scripts/delete.py --purge ROW_KEY... [--apply] [--kb DIR]

Shows what would go; --apply does it. `restore.py` brings a deleted row back, a purged one never."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.application.build_uc import build_kb  # noqa: E402
from kagkit.application.removal_uc import Removal, delete_rows, purge_rows  # noqa: E402
from scripts._wiring import KBContext, closes_snapshots, load_kb_context  # noqa: E402

IN_HISTORY = (
    "The text stays in the history of git and in every clone. Only rewriting the history of every copy removes it, "
    "and AnchorWiki does not do that."
)


def tell(ctx: KBContext, done: Removal, name: str, words: tuple[str, str, str]) -> int:
    """Prints the outcome and, when something was written, builds the store. `words`: would, did, what hung on it."""
    if not done.ok:
        print(f"FAIL {name} {done.error}", file=sys.stderr)
        return 1
    for key in done.keys:
        print(f"{words[1] if done.applied else words[0]} {key}")
    for key in done.with_them:
        print(f"  {words[2]} {key}")
    for key, why in done.behind.items():
        print(f"  stays deleted: {key} ({why})")
    for line in done.decisions:
        print(f"  decision {line}")
    if not done.applied:
        print(f"ok {name} preview: nothing was written; the same command with --apply does it")
        return 0
    built = build_kb(ctx.codec, ctx.store, ctx.clock, str(ctx.dump_dir), ctx.pack)
    if not built.ok:
        print(f"FAIL {name} the rows are written, but the store was not built: {'; '.join(built.errors or [])}", file=sys.stderr)
        return 1
    print(f"ok {name} {len(done.keys)} written, store built")
    return 0


@closes_snapshots("delete")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Delete rows with all that hangs on them; they can be restored.")
    parser.add_argument("row_key", nargs="+", metavar="ROW_KEY", help="`node:<id>` or `edge:<src>|<rel>|<dst>`")
    parser.add_argument("--reason", default="", help="Why; it is kept with the deletion")
    parser.add_argument(
        "--reinstates", action="append", metavar="ID", help="A decision that is in force again by this, or `none`; the preview names them")
    parser.add_argument("--purge", action="store_true", help="Take the text of deleted rows out of the dumps for good")
    parser.add_argument("--apply", action="store_true", help="Do it; without this only a preview")
    parser.add_argument("--kb", default="kb", help="KB directory")
    args = parser.parse_args(argv)
    if args.purge and (args.reason or args.reinstates):
        parser.error("--purge takes neither --reason nor --reinstates")

    try:
        ctx = load_kb_context(args.kb, sources="skip")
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
        if done.ok:
            print(IN_HISTORY)
        return code
    return tell(ctx, done, "delete", ("would delete", "deleted", "with it:"))


if __name__ == "__main__":
    raise SystemExit(main())
