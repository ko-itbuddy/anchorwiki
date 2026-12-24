"""CLI: uv run scripts/check.py [--kb DIR] [--gate merge]

A line starts with ok, WARN, NOT YET or FAIL; only FAIL gives exit code 1. NOT YET is a check without anything to look at,
because this KB never had such a row; where it once had one, by the git history of the KB, it is a FAIL. An index older than the files of its
source, and groups older than the rows they were made from, are a warning, and a failure with `--gate merge`.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Collection, Mapping
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("check", packages=True)  # before an import that such a Python cannot do

from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.store.sqlite_store import faults_of  # noqa: E402
from kagkit.adapters.vcs.inside import in_same_repository  # noqa: E402
from kagkit.adapters.lsp.catalog import pinned_versions  # noqa: E402
from kagkit.application.config_uc import idle_settings  # noqa: E402
from kagkit.application.check_uc import CheckResult, copied_originals, run_checks, stored_personal  # noqa: E402
from kagkit.application.missing_text_uc import missing_in  # noqa: E402
from kagkit.application.update_uc import not_begun, why_unread  # noqa: E402
from kagkit.application.sources import own_sources, resolve_source  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402
from kagkit.domain.redaction import mask_values  # noqa: E402
from kagkit.domain.told import one_line  # noqa: E402
from kagkit.domain.personal_data import looks_like  # noqa: E402
from scripts._wiring import (  # noqa: E402
    REPO_ROOT,
    KBContext,
    add_kb_option,
    closes_snapshots,
    load_kb_context,
    make_evidence_adapters,
    make_projections,
    make_records,
    make_vcs_by_kind,
)
from scripts.push_check import missing_push_check  # noqa: E402

COPIES_SHOWN = 20


def check_results(ctx: KBContext, gate: str | None = None, unreached: Mapping[str, str] | None = None) -> list[CheckResult]:
    """Every check of a loaded KB."""
    code_vcs = make_vcs_by_kind()["code"]
    # Code is read by git, which ends with an error where there is no repository.
    in_git = {k for k, spec in ctx.pack.evidence_kinds.items() if spec.adapter == "code"}
    with ctx.codec.look(str(ctx.dump_dir), "source") as unit:
        code = {str(s["name"]): s for s in own_sources(unit.find("source")) if s["kind"] in in_git}
    unseen = ctx.unseen()
    unread = {**ctx.closed(), **{name: unseen[name] for name in sorted(code.keys() & set(ctx.away()))}, **(unreached or {})}
    for name in sorted(code.keys() - unread.keys()):
        try:
            code_vcs.prefix(resolve_source(code[name], str(ctx.kb_dir), ctx.fs))
        except RuntimeError as exc:
            unread[name] = str(exc)
    return run_checks(
        fs=ctx.fs,
        codec=ctx.codec,
        store=ctx.store,
        pack=ctx.pack,
        check_rows=ctx.check_rows,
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
        unreached=unread,
        peers=ctx.peers,
        now=ctx.clock.now(),
        grouper=ctx.cfg.grouper,
        folders=ctx.folders,
    )


def print_checks(ctx: KBContext, results: Collection[CheckResult]) -> tuple[bool, int]:
    """Prints each check: (whether one failed, how many had nothing to look at so far)."""
    state, records = ctx.codec.load(str(ctx.dump_dir)), make_records(ctx.dump_dir)
    waits = not_begun(state.rows, results, records, state.times)
    for r in results:
        print(f"NOT YET: {r.name}, nothing was checked here; {waits[r.name]}" if r.name in waits else r.format())
    if any(r.empty and not r.ok and r.name not in waits for r in results) and (why := why_unread(records)):
        print(f"WARN the history of this knowledge base could not be read, so what is empty counts as lost: {one_line(why)}")
    try:
        idle = idle_settings(ctx.fs, str(REPO_ROOT / "kag.yaml"), str(ctx.kb_dir / "kag.yaml"))
    except (OSError, ValueError) as exc:
        idle = {}
        print(f"WARN kag.yaml could not be read: {one_line(str(exc))}")
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        for file, key, reason in unit.refused():
            print(f"REFUSED {one_line(mask_values(f'{file} {key}: {reason}'))}")
        if missing := missing_in(unit):
            print(f"WARN {missing.sentence(str(ctx.kb_dir))}")
    for path, names in idle.items():
        print(f"WARN {one_line(path)} holds settings that change nothing: {one_line(', '.join(names))}. Take them out; the models of the agents "
              "stand in agent-src/models.toml")
    for source, document, kind, count in stored_personal(state.rows.table("chunk"), ctx.cfg.personal):
        print(f"NOTE personal data in source {source!r}: {one_line(document)}: {looks_like(kind)}, {count} found")
    _print_copies(ctx, state.rows)
    unseen = ctx.unseen()
    for name, place in ctx.away().items():
        print(f"WARN {ctx.not_checked(name, unseen[name], place)}")
    return any(not r.ok and r.name not in waits for r in results), len(waits)


def _print_copies(ctx: KBContext, rows: Rows) -> None:
    """Warnings only: the two limits come from small wikis, so this never fails a check."""
    looked = copied_originals(ctx.fs, rows, ctx.pack, str(ctx.kb_dir), partial(in_same_repository, ctx.kb_dir))
    said = [copy.said() for copy in looked.copies]
    if len(said) > COPIES_SHOWN:
        said[COPIES_SHOWN:] = [f"copied text: 그 밖에 {len(said) - COPIES_SHOWN}곳 ({len(said) - COPIES_SHOWN} more)"]
    for line in said + looked.not_compared():
        print(f"WARN {one_line(mask_values(line))}")


def check_kb(ctx: KBContext, gate: str | None = None) -> int:
    """Print the checks of a loaded KB; the exit code."""
    failed, _ = print_checks(ctx, check_results(ctx, gate))
    return int(failed)


@closes_snapshots("check")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run KB verification checks C1-C22.")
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
            codec=SqlDumpCodec(),
            store=None,
            pack=None,
            check_rows=faults_of,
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
