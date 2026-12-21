"""CLI: uv run scripts/check.py [--kb DIR]"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.projection.agy_proj import AgyProjection  # noqa: E402
from kagkit.adapters.projection.claude_proj import ClaudeProjection  # noqa: E402
from kagkit.adapters.projection.codex_proj import CodexProjection  # noqa: E402
from kagkit.application.check_uc import run_checks  # noqa: E402
from scripts._wiring import load_kb_context, make_evidence_adapters  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run KB verification checks C1-C13.")
    parser.add_argument("--kb", default="kb", help="KB directory")
    args = parser.parse_args(argv)

    kb_path = Path(args.kb).resolve()
    fs = LocalFS(ROOT)
    try:
        ctx = load_kb_context(args.kb)
    except FileNotFoundError:
        results = run_checks(
            fs=fs,
            codec=SqlDumpCodec(),
            store=None,
            pack=None,
            kb_dir=str(kb_path),
            dump_dir=str(kb_path / "dumps"),
        )
        for r in results:
            print(r.format())
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL C1_pack_valid {exc}")
        return 1

    results = run_checks(
        fs=ctx.fs,
        codec=ctx.codec,
        store=ctx.store,
        pack=ctx.pack,
        kb_dir=str(ctx.kb_dir),
        dump_dir=str(ctx.dump_dir),
        evidence_adapters=make_evidence_adapters(ctx.kb_dir),
        projections=[ClaudeProjection(), CodexProjection(), AgyProjection()],
        enable_evidence_checks=True,
        enable_review_checks=True,
        enable_projection_check=True,
    )
    ok = True
    for r in results:
        print(r.format())
        if not r.ok:
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
