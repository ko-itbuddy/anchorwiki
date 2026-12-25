"""CLI: uv run scripts/build.py [--kb DIR]"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("build", packages=True)  # before an import that such a Python cannot do

from kagkit.application.build_uc import build_kb  # noqa: E402
from kagkit.application.missing_text_uc import missing_texts  # noqa: E402
from scripts._copies import tell_cleared  # noqa: E402
from scripts._wiring import add_kb_option, closes_snapshots, load_kb_context, with_texts_to_build  # noqa: E402


@closes_snapshots("build")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rebuild derived KB query store from dumps.")
    add_kb_option(parser)
    parser.add_argument(
        "--discard-db-changes", action="store_true",
        help="Replace the database even if it was changed after its build (a recovery copy is not needed)",
    )
    args = parser.parse_args(argv)

    try:
        ctx = with_texts_to_build(load_kb_context(args.kb, sources="skip"))
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL build {exc}", file=sys.stderr)
        return 1

    res = build_kb(ctx.codec, ctx.store, ctx.clock, str(ctx.dump_dir), ctx.pack, discard_db_changes=args.discard_db_changes)
    if res.warning:
        print(f"WARN build {res.warning}", file=sys.stderr)
    if not res.ok:
        for err in res.errors or []:
            print(f"FAIL build {err}", file=sys.stderr)
        return 1
    tell_cleared(ctx, "build")
    if missing := missing_texts(ctx.codec, str(ctx.dump_dir)):
        print(f"WARN build {missing.sentence(str(ctx.kb_dir))}", file=sys.stderr)
    counts = res.counts or {}
    print(
        f"ok build store={ctx.cfg.store} fp={res.fingerprint[:12]} "
        f"nodes={counts.get('node', 0)} chunks={counts.get('chunk', 0)} "
        f"evidence={counts.get('evidence', 0)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
