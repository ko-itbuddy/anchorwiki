"""CLI: uv run scripts/refresh.py [--kb DIR]"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.application.refresh_uc import refresh_evidence  # noqa: E402
from scripts._wiring import (  # noqa: E402
    closes_snapshots,
    load_kb_context,
    make_evidence_adapters,
    make_vcs_by_kind,
    report_refused,
)


@closes_snapshots("refresh")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Re-anchor moved evidence and downgrade changed/gone rows.")
    parser.add_argument("--kb", default="kb", help="KB directory")
    args = parser.parse_args(argv)

    try:
        ctx = load_kb_context(args.kb)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL refresh {exc}", file=sys.stderr)
        return 1

    res = refresh_evidence(
        ctx.fs,
        ctx.codec,
        ctx.clock,
        ctx.pack,
        make_evidence_adapters(ctx.kb_dir),
        kb_dir=str(ctx.kb_dir),
        dump_dir=str(ctx.dump_dir),
        code_vcs=make_vcs_by_kind()["code"],
    )
    if not res.ok:
        for err in res.errors:
            print(f"FAIL refresh {err}", file=sys.stderr)
        return res.exit_code
    print(
        f"{'FAIL' if res.refused else 'ok'} refresh moved={res.moved} downgraded={len(res.downgraded)} "
        f"superseded={len(res.superseded)} skipped_docs={len(res.skipped_docs or [])} "
        f"refetched_docs={len(res.refetched_docs or [])} refused={len(res.refused)}"
    )
    for item in res.downgraded:
        print(f"  review_needed {item}")
    for item in res.superseded:
        print(f"  superseded {item}")
    return report_refused(res.refused)


if __name__ == "__main__":
    raise SystemExit(main())
