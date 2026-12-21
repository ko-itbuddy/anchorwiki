"""CLI: uv run scripts/record.py TABLE --json '{...}' [--evidence '[...]'] [--kb DIR]"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.application.gateway import record_row  # noqa: E402
from kagkit.domain.model import TABLE_SPECS, normalize_row  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write a validated row through the gateway.")
    parser.add_argument("table", help="Target table name")
    parser.add_argument("--json", dest="row_json", required=True, help="Row data as JSON object")
    parser.add_argument(
        "--evidence",
        dest="ev_json",
        default=None,
        help="Optional evidence row object or JSON list of evidence rows",
    )
    parser.add_argument("--kb", default="kb", help="KB directory")
    args = parser.parse_args(argv)

    if args.table not in TABLE_SPECS:
        print(f"FAIL record unknown table: {args.table}", file=sys.stderr)
        return 2

    try:
        row_data = json.loads(args.row_json)
        if not isinstance(row_data, dict):
            raise ValueError("--json must be a JSON object")
        ev_list = None
        if args.ev_json:
            parsed_ev = json.loads(args.ev_json)
            ev_list = parsed_ev if isinstance(parsed_ev, list) else [parsed_ev]
    except ValueError as exc:
        print(f"FAIL record invalid JSON: {exc}", file=sys.stderr)
        return 2

    try:
        normalize_row(args.table, row_data)
    except (ValueError, KeyError, TypeError) as exc:
        print(f"FAIL record invalid row for {args.table}: {exc}", file=sys.stderr)
        return 2

    if ev_list is not None:
        try:
            for ev in ev_list:
                if not isinstance(ev, dict):
                    raise ValueError("each evidence item must be a JSON object")
                for req_key in ("kind", "source", "locator_json", "anchor_json"):
                    if req_key not in ev:
                        raise ValueError(f"evidence missing column {req_key}")
                normalize_row(
                    "evidence",
                    {
                        "row_key": "node:_check",
                        "seq": int(ev.get("seq", 1)),
                        "kind": ev["kind"],
                        "source": ev["source"],
                        "locator_json": ev["locator_json"],
                        "anchor_json": ev["anchor_json"],
                    },
                )
        except (ValueError, KeyError, TypeError) as exc:
            print(f"FAIL record invalid --evidence: {exc}", file=sys.stderr)
            return 2

    try:
        ctx = load_kb_context(args.kb)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL record {exc}", file=sys.stderr)
        return 1

    res = record_row(
        ctx.codec,
        ctx.store,
        str(ctx.dump_dir),
        ctx.pack,
        args.table,
        row_data,
        ev_list,
    )
    if not res.ok:
        print(f"FAIL record {res.error}", file=sys.stderr)
        return 1
    print(f"ok record {args.table} applied={res.applied}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
