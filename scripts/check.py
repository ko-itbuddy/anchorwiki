"""CLI: uv run scripts/check.py [--kb DIR] [--gate merge]

A line starts with ok, WARN or FAIL; only FAIL gives exit code 1. An index older than the files of its
source, and groups older than the rows they were made from, are a warning, and a failure with `--gate merge`.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.lsp.catalog import pinned_versions  # noqa: E402
from kagkit.application.check_uc import run_checks  # noqa: E402
from kagkit.domain.model import DUMP_FORMATS  # noqa: E402
from scripts._wiring import (  # noqa: E402
    KBContext,
    add_kb_option,
    closes_snapshots,
    load_kb_context,
    make_evidence_adapters,
    make_projections,
    make_vcs_by_kind,
)
from scripts.push_check import missing_push_check  # noqa: E402


def check_results(ctx: KBContext, gate: str | None = None, unreached: Mapping[str, str] | None = None) -> list[CheckResult]:
    """Every check of a loaded KB."""
    code_vcs = make_vcs_by_kind()["code"]
    if code_vcs.tracked(str(ctx.kb_dir / ".state")):
        print(
            f"warning: git keeps files of {ctx.kb_dir / '.state'}, which belong to one machine only. "
            "Add `.state/` to .gitignore and run `git rm -r --cached` on that folder",
            file=sys.stderr,
        )
    return run_checks(
        fs=ctx.fs,
        codec=ctx.codec,
        store=ctx.store,
        pack=ctx.pack,
        kb_dir=str(ctx.kb_dir),
        dump_dir=str(ctx.dump_dir),
        evidence_adapters=make_evidence_adapters(ctx.kb_dir),
        projections=make_projections(),
        enable_evidence_checks=True,
        enable_review_checks=True,
        enable_projection_check=True,
        enable_index_check=True,
        code_vcs=code_vcs,
        merge_gate=gate == "merge",
        fallback_ok=ctx.cfg.fallback_ok,
        server_versions=pinned_versions(),
        unreached=unreached,
        peers=ctx.peers,
        now=ctx.clock.now(),
        grouper=ctx.cfg.grouper,
        folders=ctx.folders,
    )


def check_kb(ctx: KBContext, gate: str | None = None) -> int:
    """Print the checks of a loaded KB; the exit code."""
    results = check_results(ctx, gate)
    for r in results:
        print(r.format())
    return 0 if all(r.ok for r in results) else 1


@closes_snapshots("check")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run KB verification checks C1-C21.")
    add_kb_option(parser)
    parser.add_argument("--gate", choices=["merge"], help="also fail when an index is behind its source")
    args = parser.parse_args(argv)

    kb_path = Path(args.kb).resolve()
    fs = LocalFS(ROOT)
    try:
        ctx = load_kb_context(args.kb)
    except FileNotFoundError:
        results = run_checks(
            fs=fs,
            codec=SqlDumpCodec(list(DUMP_FORMATS)[-1]),  # it reads the older ones too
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

    code = check_kb(ctx, args.gate)
    if said := missing_push_check(ctx.kb_dir):
        print(said)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
