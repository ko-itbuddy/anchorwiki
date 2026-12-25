"""CLI: uv run scripts/promote.py ROW_KEY [--kb DIR]"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("promote", packages=True)  # before an import that such a Python cannot do

from kagkit.application.base_uc import binding_problem  # noqa: E402
from kagkit.application.evidence_gate_uc import stale_evidence  # noqa: E402
from kagkit.application.proof_uc import CitedCode, host_problem, kept_call_problem  # noqa: E402
from kagkit.application.review_uc import promote_row, told_of_sessions  # noqa: E402
from kagkit.domain.node_id import evidence_by_key  # noqa: E402
from kagkit.domain.row_hash import checked_by_person, row_key_for_row  # noqa: E402
from kagkit.domain.writer_rules import fills_no_gap  # noqa: E402
from scripts._wiring import add_kb_option, closes_snapshots, load_kb_context, make_evidence_adapters, named_row  # noqa: E402


@closes_snapshots("promote")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Promote a reviewed row to confirmed.")
    parser.add_argument("row_key", help="Canonical row key (e.g. node:fn.shop-code/refunds.py::check_refund_window)")
    add_kb_option(parser)
    args = parser.parse_args(argv)

    try:
        ctx = load_kb_context(args.kb)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL promote {exc}", file=sys.stderr)
        return 1

    if (key := named_row(ctx, args.row_key, ("promote.py", argv), key=True)) is None:
        return 2
    args.row_key = key

    with ctx.codec.look(str(ctx.dump_dir), "evidence") as unit:
        evidence = unit.find("evidence", row_key=args.row_key)
    problems = stale_evidence(
        ctx.fs, ctx.codec, ctx.pack, make_evidence_adapters(ctx.kb_dir), evidence,
        kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir)
    )
    if problems:
        for problem in problems:
            print(f"FAIL promote {problem}", file=sys.stderr)
        return 1

    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        rows = unit.everything()
        binding = next((n for n in rows.table("node") if f"node:{n['id']}" == args.row_key), None)
        host = ""
        if binding is not None and binding["type"] == "binding":
            adapter = make_evidence_adapters(ctx.kb_dir)["code"]
            host = host_problem(binding, evidence, CitedCode(ctx.fs, rows, ctx.pack, adapter, str(ctx.kb_dir)))
        if problem := binding_problem(ctx.fs, rows, str(ctx.kb_dir), binding, args.row_key in checked_by_person(rows), host):
            print(f"FAIL promote {problem}", file=sys.stderr)
            return 1

        edge = next((e for e in rows.table("edge") if row_key_for_row("edge", e) == args.row_key), None)
        if edge is not None and edge["rel"] == "calls" and args.row_key not in checked_by_person(rows) and fills_no_gap(rows, ctx.pack, edge):
            code = CitedCode(ctx.fs, rows, ctx.pack, make_evidence_adapters(ctx.kb_dir)["code"], str(ctx.kb_dir))
            if problem := kept_call_problem(edge, evidence, evidence_by_key(rows), code):
                print(f"FAIL promote {problem}", file=sys.stderr)
                return 1

    res = promote_row(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows, args.row_key)
    if not res.ok:
        print(f"FAIL promote {res.error}", file=sys.stderr)
        return 1
    print(f"ok promote {args.row_key} confidence=confirmed")
    if said := told_of_sessions(ctx.codec, str(ctx.dump_dir), args.row_key):
        print(said)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
