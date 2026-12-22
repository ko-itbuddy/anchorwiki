"""CLI: uv run scripts/eval.py [--kb DIR] [--eval PATH]"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.application.eval_uc import run_eval  # noqa: E402
from scripts._wiring import closes_snapshots, load_kb_context, make_evidence_adapters  # noqa: E402


@closes_snapshots("eval")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate KB retrieval with and without term expansion.")
    parser.add_argument("--kb", default="kb", help="KB directory")
    parser.add_argument("--eval", dest="eval_path", default=None, help="Path to eval.json")
    args = parser.parse_args(argv)

    try:
        ctx = load_kb_context(args.kb)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL eval {exc}", file=sys.stderr)
        return 1

    eval_path = Path(args.eval_path) if args.eval_path else (ctx.kb_dir.parent / "eval.json")
    if not eval_path.is_file():
        print(f"FAIL eval file not found: {eval_path}", file=sys.stderr)
        return 1
    try:
        eval_items = json.loads(eval_path.read_text(encoding="utf-8"))
        if not isinstance(eval_items, list):
            raise ValueError("eval.json must be a JSON list")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL eval invalid eval.json: {exc}", file=sys.stderr)
        return 1

    res = run_eval(
        fs=ctx.fs,
        codec=ctx.codec,
        store=ctx.store,
        clock=ctx.clock,
        pack=ctx.pack,
        evidence_adapters=make_evidence_adapters(ctx.kb_dir),
        kb_dir=str(ctx.kb_dir),
        dump_dir=str(ctx.dump_dir),
        eval_items=eval_items,
    )
    if not res.ok:
        print(f"FAIL eval {res.error}", file=sys.stderr)
        return 1
    for line in res.details:
        print(line)
    print(
        f"ok eval total={res.total} plain={res.hits_plain}/{res.total} "
        f"aligned={res.hits_aligned}/{res.total}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
