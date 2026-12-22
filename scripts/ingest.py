"""CLI: uv run scripts/ingest.py [--source NAME] [--kb DIR]"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.application.ingest_uc import ingest_sources  # noqa: E402
from scripts._wiring import (  # noqa: E402
    closes_snapshots,
    load_kb_context,
    make_evidence_adapters,
    make_vcs_by_kind,
    report_refused,
)


@closes_snapshots("ingest")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chunk registered KB sources into dumps/chunk.")
    parser.add_argument("--source", default=None, help="Limit ingestion to one source name")
    parser.add_argument("--kb", default="kb", help="KB directory")
    args = parser.parse_args(argv)

    try:
        ctx = load_kb_context(args.kb)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL ingest {exc}", file=sys.stderr)
        return 1

    res = ingest_sources(
        ctx.fs,
        ctx.codec,
        ctx.pack,
        make_vcs_by_kind(),
        make_evidence_adapters(ctx.kb_dir),
        kb_dir=str(ctx.kb_dir),
        dump_dir=str(ctx.dump_dir),
        source_filter=args.source,
    )
    if not res.ok:
        report_refused(res.refused)
        for err in res.errors:
            print(f"FAIL ingest {err}", file=sys.stderr)
        return 1
    print(f"{'FAIL' if res.refused else 'ok'} ingest chunks={res.chunks_written} refused={len(res.refused)}")
    return report_refused(res.refused)


if __name__ == "__main__":
    raise SystemExit(main())
