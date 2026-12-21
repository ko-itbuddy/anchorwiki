"""CLI: uv run scripts/promote.py ROW_KEY [--kb DIR]"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.application.review_uc import promote_row  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Promote a reviewed row to confirmed.")
    parser.add_argument("row_key", help="Canonical row key (e.g. node:fn.refunds.check_refund_window)")
    parser.add_argument("--kb", default="kb", help="KB directory")
    args = parser.parse_args(argv)

    try:
        ctx = load_kb_context(args.kb)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL promote {exc}", file=sys.stderr)
        return 1

    res = promote_row(ctx.codec, ctx.store, str(ctx.dump_dir), ctx.pack, args.row_key)
    if not res.ok:
        print(f"FAIL promote {res.error}", file=sys.stderr)
        return 1
    print(f"ok promote {args.row_key} confidence=confirmed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
