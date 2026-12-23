"""Thin CLI driving adapter: uv run scripts/connect.py figma|confluence|jira ..."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("connect")  # before an import that such a Python cannot do

from kagkit.application.connect_uc import check_remote_unit_status, sync_remote_unit  # noqa: E402
from kagkit.application.unit_uc import resolve_source_dir  # noqa: E402
from kagkit.domain.redaction import RefusedContent  # noqa: E402
from kagkit.domain.design_unit import MAX_UNIT_DIMENSION_PX  # noqa: E402
from scripts._wiring import add_kb_option, closes_snapshots, load_kb_context, make_connector, report_refused  # noqa: E402


@closes_snapshots("connect")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sync unit-level image+document bundles with mandatory origin_url from Figma, Confluence, or Jira."
    )
    parser.add_argument("connector", choices=["figma", "confluence", "jira"])
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_parse = sub.add_parser("parse-url", help="Parse a Figma, Confluence, or Jira URL/ID.")
    p_parse.add_argument("target", help="URL or identifier")

    p_list = sub.add_parser("list", help="List shallow unit metadata (no full dump).")
    p_list.add_argument("target", help="File/space/issue target")

    p_status = sub.add_parser("status", help="Compare remote revision against local .unit.md.")
    p_status.add_argument("target", help="Remote URL/ID")
    add_kb_option(p_status)
    p_status.add_argument("--source", required=True, help="Registered source name")
    p_status.add_argument("--unit-id", required=True, help="Local unit id")

    p_sync = sub.add_parser("sync", help="Fetch one unit's structured spec + image into cache + .unit.md.")
    p_sync.add_argument("target", help="Figma node URL, Confluence page URL/id, or Jira browse URL/key")
    add_kb_option(p_sync)
    p_sync.add_argument("--source", required=True, help="Registered source name")
    p_sync.add_argument("--unit-id", default="", help="Optional unit id override")
    p_sync.add_argument("--max-px", type=int, default=MAX_UNIT_DIMENSION_PX, help="Max unit image px")

    args = parser.parse_args(argv)
    conn = make_connector(args.connector)

    try:
        target = conn.parse_target(args.target)
    except ValueError as exc:
        print(f"FAIL connect {args.connector} {exc}", file=sys.stderr)
        return 2

    if args.cmd == "parse-url":
        print(json.dumps(target, ensure_ascii=False, sort_keys=True))
        return 0

    try:
        if args.cmd == "list":
            units = conn.list_units(target)
            print(json.dumps({"connector": args.connector, "units": units}, ensure_ascii=False, indent=2))
            return 0

        ctx = load_kb_context(args.kb, sources="verify" if args.cmd == "sync" else "read")
        src_dir = resolve_source_dir(ctx.fs, ctx.codec, str(ctx.kb_dir), str(ctx.dump_dir), args.source)

        if args.cmd == "status":
            res = check_remote_unit_status(ctx.fs, conn, target, source_dir=src_dir, unit_id=args.unit_id)
            print(json.dumps(res.data, ensure_ascii=False, sort_keys=True))
            return res.exit_code

        if args.cmd == "sync":
            res = sync_remote_unit(
                conn,
                target,
                source_name=args.source,
                source_dir=src_dir,
                unit_id=args.unit_id,
                max_px=args.max_px,
            )
            print(f"ok connect {args.connector} sync {res.message}")
            return res.exit_code
    except RefusedContent as exc:
        return report_refused([exc.refusal])
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL connect {args.connector} {args.cmd} {exc}", file=sys.stderr)
        return 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
