"""CLI: uv run scripts/restore.py ROW_KEY... [--apply] [--kb DIR]

Shows what would come back and what no longer fits; --apply does it. Rows that need each other go into one command."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("restore", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.application.removal_uc import restore_rows  # noqa: E402
from scripts._wiring import add_kb_option, closes_snapshots, load_kb_context, named_rows  # noqa: E402
from scripts.delete import tell  # noqa: E402


@closes_snapshots("restore")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bring deleted rows back, unconfirmed: they are reviewed anew.")
    parser.add_argument("row_key", nargs="+", metavar="ROW_KEY", help="`node:<id>` or `edge:<src>|<rel>|<dst>`")
    parser.add_argument("--apply", action="store_true", help="Do it; without this only a preview")
    add_kb_option(parser)
    args = parser.parse_args(argv)

    try:
        ctx = load_kb_context(args.kb, sources="skip")
        if (keys := named_rows(ctx, args.row_key, ("restore.py", argv))) is None:
            return 2
        args.row_key = keys
        done = restore_rows(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.clock, args.row_key, ctx.check_rows, apply=args.apply)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL restore {exc}", file=sys.stderr)
        return 1
    return tell(ctx, done, "restore", ("would restore", "restored", "with it:"))


if __name__ == "__main__":
    raise SystemExit(main())
