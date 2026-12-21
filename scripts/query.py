"""CLI: uv run scripts/query.py [--kb DIR] [--plan plan.json] ["question"]"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.application.query_uc import execute_query  # noqa: E402
from kagkit.application.sync_uc import sync_kb  # noqa: E402
from kagkit.domain.logical_form import parse_plan  # noqa: E402
from scripts._wiring import (  # noqa: E402
    load_kb_context,
    make_cache,
    make_evidence_adapters,
    make_vcs_by_kind,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Query KB with deterministic logical-form plans.")
    parser.add_argument("question", nargs="?", default=None, help="Question text")
    parser.add_argument("--plan", default=None, help="Path to logical-form JSON plan")
    parser.add_argument("--kb", default="kb", help="KB directory")
    parser.add_argument("--no-align", action="store_true", help="Disable term alignment expansion")
    parser.add_argument("--sync", default="manual", choices=["manual", "auto", "always"], help="Run static sync before querying")
    args = parser.parse_args(argv)

    if not args.question and not args.plan:
        print("FAIL query provide a question or --plan", file=sys.stderr)
        return 2

    try:
        ctx = load_kb_context(args.kb)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL query {exc}", file=sys.stderr)
        return 1

    plan = None
    if args.plan:
        try:
            plan_data = json.loads(Path(args.plan).read_text(encoding="utf-8"))
            plan = parse_plan(plan_data, max_steps=ctx.pack.max_steps)
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL query invalid plan: {exc}", file=sys.stderr)
            return 2

    cache = None
    try:
        cache = make_cache(ctx.cfg.cache)
    except Exception:  # noqa: BLE001
        cache = None

    adapters = make_evidence_adapters(ctx.kb_dir)
    if args.sync != "manual":
        sres = sync_kb(
            ctx.fs,
            ctx.codec,
            ctx.store,
            ctx.clock,
            ctx.pack,
            make_vcs_by_kind(),
            adapters,
            kb_dir=str(ctx.kb_dir),
            dump_dir=str(ctx.dump_dir),
            mode="auto_before_io" if args.sync == "auto" else "always",
        )
        if not sres.ok:
            for err in sres.errors:
                print(f"FAIL query sync {err}", file=sys.stderr)
            return sres.exit_code

    res = execute_query(
        fs=ctx.fs,
        codec=ctx.codec,
        store=ctx.store,
        clock=ctx.clock,
        pack=ctx.pack,
        evidence_adapters=adapters,
        kb_dir=str(ctx.kb_dir),
        dump_dir=str(ctx.dump_dir),
        question=args.question,
        plan=plan,
        use_alignment=not args.no_align,
        cache=cache,
    )
    if not res.ok:
        for err in res.errors:
            print(f"FAIL query {err}", file=sys.stderr)
        return res.exit_code
    print(res.rendered_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
