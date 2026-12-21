"""CLI: uv run scripts/review.py next|add [--kb DIR] ..."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.application.review_uc import add_review_verdict, next_review_item  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect next review item or record a reviewer verdict.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_next = sub.add_parser("next", help="Print the next unreviewed heuristic row (evidence only)")
    p_next.add_argument("--kb", default="kb", help="KB directory")

    p_add = sub.add_parser("add", help="Append a reviewer verdict (round 1..3)")
    p_add.add_argument("--row-key", required=True, help="Canonical row key (e.g. node:fn.x)")
    p_add.add_argument("--verdict", required=True, choices=["pass", "refuted", "unresolved"])
    p_add.add_argument("--reason", required=True, help="Reviewer reason")
    p_add.add_argument("--sha256", default=None, help="Optional expected row_sha256")
    p_add.add_argument("--kb", default="kb", help="KB directory")

    args = parser.parse_args(argv)
    try:
        ctx = load_kb_context(args.kb)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL review {exc}", file=sys.stderr)
        return 1

    if args.cmd == "next":
        rows = ctx.codec.read(str(ctx.dump_dir))
        item = next_review_item(rows)
        if item is None:
            print("ok review next none")
            return 0
        payload = {
            "row_key": item.row_key,
            "table": item.table,
            "next_round": item.next_round,
            "row_sha256": item.row_sha256,
            "row": item.row,
            "evidence": item.evidence,
            "checklist_version": ctx.pack.checklist_version,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
        return 0

    if args.cmd == "add":
        res = add_review_verdict(
            ctx.codec,
            ctx.store,
            ctx.clock,
            str(ctx.dump_dir),
            ctx.pack,
            row_key=args.row_key,
            verdict=args.verdict,
            reason=args.reason,
            expected_sha256=args.sha256,
        )
        if not res.ok:
            print(f"FAIL review add {res.error}", file=sys.stderr)
            return 1
        print(f"ok review add {args.row_key} verdict={args.verdict}")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
