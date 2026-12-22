"""CLI: uv run scripts/migrate.py [--kb DIR]"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.application.migrate_uc import apply_pending_migrations  # noqa: E402
from scripts._wiring import load_kb_context, report_refused  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply pending pack migrations to KB dumps.")
    parser.add_argument("--kb", default="kb", help="KB directory")
    args = parser.parse_args(argv)

    try:
        ctx = load_kb_context(args.kb, sources="skip")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL migrate {exc}", file=sys.stderr)
        return 1

    res = apply_pending_migrations(ctx.codec, ctx.clock, str(ctx.dump_dir), ctx.pack)
    if res.refused:
        print(f"FAIL migrate applied=0 refused={len(res.refused)} (nothing written; fix the source and rerun)")
        return report_refused(res.refused)
    if not res.ok:
        for err in res.errors:
            print(f"FAIL migrate {err}", file=sys.stderr)
        return 1
    print(f"ok migrate applied={len(res.applied)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
