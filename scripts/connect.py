"""CLI: uv run scripts/connect.py figma|confluence parse-url|list|status|sync ..."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.connectors.confluence import ConfluenceConnector  # noqa: E402
from kagkit.adapters.connectors.figma import FigmaConnector  # noqa: E402
from kagkit.domain.design_unit import MAX_UNIT_DIMENSION_PX, parse_unit_markdown, sanitize_unit_slug  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402


def _resolve_source_dir(kb_arg: str, source_name: str) -> Path:
    ctx = load_kb_context(kb_arg)
    rows = ctx.codec.read(str(ctx.dump_dir))
    for raw in rows.table("source"):
        if str(raw["name"]) == source_name:
            loc = str(raw["location"])
            return Path(ctx.fs.resolve_path(str(ctx.kb_dir), loc))
    raise KeyError(f"source not registered in KB: {source_name!r}")


def _make_connector(kind: str):
    if kind == "figma":
        return FigmaConnector()
    if kind == "confluence":
        return ConfluenceConnector()
    raise ValueError(f"unsupported connector: {kind!r}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sync unit-level image+document bundles from Figma or Confluence."
    )
    parser.add_argument("connector", choices=["figma", "confluence"])
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_parse = sub.add_parser("parse-url", help="Parse a Figma or Confluence URL/ID.")
    p_parse.add_argument("target", help="URL or identifier")

    p_list = sub.add_parser("list", help="List shallow unit metadata (no full dump).")
    p_list.add_argument("target", help="Figma file URL/key or Confluence space/page URL")

    p_status = sub.add_parser("status", help="Compare remote revision against local .unit.md.")
    p_status.add_argument("target", help="Figma URL/key or Confluence URL/page_id")
    p_status.add_argument("--kb", default="kb", help="KB directory")
    p_status.add_argument("--source", required=True, help="Registered source name")
    p_status.add_argument("--unit-id", required=True, help="Local unit id")

    p_sync = sub.add_parser("sync", help="Fetch one unit's spec + image into cache + .unit.md.")
    p_sync.add_argument("target", help="Figma node URL or Confluence page URL/id")
    p_sync.add_argument("--kb", default="kb", help="KB directory")
    p_sync.add_argument("--source", required=True, help="Registered source name")
    p_sync.add_argument("--unit-id", default="", help="Optional unit id override")
    p_sync.add_argument("--max-px", type=int, default=MAX_UNIT_DIMENSION_PX, help="Max unit image px")

    args = parser.parse_args(argv)
    conn = _make_connector(args.connector)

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

        src_dir = _resolve_source_dir(args.kb, args.source)
        if args.cmd == "status":
            rev = conn.current_revision(target)
            unit_file = src_dir / f"{sanitize_unit_slug(args.unit_id)}.unit.md"
            if not unit_file.is_file():
                print(json.dumps({"status": "missing", "remote_revision": rev}, ensure_ascii=False))
                return 0
            spec = parse_unit_markdown(unit_file.read_text(encoding="utf-8"), fallback_unit_id=args.unit_id)
            local_rev = spec.version.lstrip("v") if args.connector == "confluence" else spec.version
            unchanged = bool(rev) and str(rev) == str(local_rev)
            print(
                json.dumps(
                    {
                        "status": "unchanged" if unchanged else "stale",
                        "local_version": spec.version,
                        "remote_revision": rev,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
            return 0

        if args.cmd == "sync":
            spec = conn.sync_unit(
                target,
                source_name=args.source,
                source_dir=str(src_dir),
                unit_id=args.unit_id,
                max_px=args.max_px,
            )
            print(f"ok connect {args.connector} sync unit={spec.unit_id} version={spec.version}")
            return 0
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL connect {args.connector} {args.cmd} {exc}", file=sys.stderr)
        return 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
