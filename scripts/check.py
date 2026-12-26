"""CLI: uv run scripts/check.py [--kb DIR] [--gate merge]

A line starts with ok, WARN, NOT YET or FAIL; only FAIL gives exit code 1. NOT YET is a check without anything to look at,
because this KB never had such a row; where it once had one, by the git history of the KB, it is a FAIL. An index older than the files of its
source, and groups older than the rows they were made from, are a warning, and a failure with `--gate merge`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Collection, Mapping
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("check", packages=True)  # before an import that such a Python cannot do

from kagkit.adapters.vcs.git_env import NotAccepted  # noqa: E402
from kagkit.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from kagkit.adapters.vcs.inside import in_same_repository, is_inside  # noqa: E402
from kagkit.adapters.vcs.trust import shown  # noqa: E402
from kagkit.adapters.lsp.catalog import pinned_versions  # noqa: E402
from kagkit.adapters.program import as_commands_for  # noqa: E402
from kagkit.application.config_uc import idle_settings  # noqa: E402
from kagkit.application.check_uc import CheckResult, copied_originals, files_not_in_git, run_checks, stored_personal  # noqa: E402
from kagkit.application.hygiene_uc import baseline_entries, find_duplicate_locators, find_orphans, split_against_baseline  # noqa: E402
from kagkit.application.missing_text_uc import missing_in  # noqa: E402
from kagkit.application.update_uc import not_begun, why_unread  # noqa: E402
from kagkit.application.sources import own_sources, resolve_source  # noqa: E402
from kagkit.domain.checks import pack_valid  # noqa: E402
from kagkit.domain.model import Rows, local_columns  # noqa: E402
from kagkit.domain.redaction import mask_values  # noqa: E402
from kagkit.domain.shell_words import quoted  # noqa: E402
from kagkit.domain.told import one_line  # noqa: E402
from kagkit.domain.personal_data import looks_like  # noqa: E402
from scripts._linked import linked_lines  # noqa: E402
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


def check_results(
    ctx: KBContext, gate: str | None = None, unreached: Mapping[str, str] | None = None, *, offline: bool = False,
) -> list[CheckResult]:
    """Every check of a loaded KB."""
    if offline:
        results = run_checks(
            fs=ctx.fs,
            codec=ctx.codec,
            store=ctx.store,
            pack=ctx.pack,
            check_rows=ctx.check_rows,
            kb_dir=str(ctx.kb_dir),
            dump_dir=str(ctx.dump_dir),
            evidence_adapters={},
            projections=make_projections(),
            enable_evidence_checks=False,
            enable_review_checks=True,
            enable_projection_check=ctx.kb_dir.resolve().is_relative_to(ROOT),
            enable_index_check=False,
            code_vcs=None,
            merge_gate=False,
            fallback_ok=ctx.cfg.fallback_ok,
            own_reader=ctx.cfg.own_reader,
            server_versions=pinned_versions(),
            unreached=unreached or {},
            peers=ctx.peers,
            now=ctx.clock.now(),
            grouper=ctx.cfg.grouper,
            folders=ctx.folders,
        )
        results.extend([
            CheckResult("C7_evidence_fresh", True, "skipped (--offline): sources not checked", warning=True),
            CheckResult("C8_evidence_readable", True, "skipped (--offline): sources not checked", warning=True),
            CheckResult("C15_sources_indexed", True, "skipped (--offline): sources not checked", warning=True),
        ])
        def _check_number(name: str) -> int:
            head = name.split("_", 1)[0].removeprefix("C")
            return int(head) if head.isdigit() else 999

        results.sort(key=lambda r: (_check_number(r.name), r.name))
        return results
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
        enable_projection_check=ctx.kb_dir.resolve().is_relative_to(ROOT),  # a wiki elsewhere has no part in the files of this program
        enable_index_check=True,
        code_vcs=code_vcs,
        merge_gate=gate == "merge",
        fallback_ok=ctx.cfg.fallback_ok,
        own_reader=ctx.cfg.own_reader,
        server_versions=pinned_versions(),
        unreached=unread,
        peers=ctx.peers,
        now=ctx.clock.now(),
        grouper=ctx.cfg.grouper,
        folders=ctx.folders,
    )


def print_checks(ctx: KBContext, results: Collection[CheckResult], *, offline: bool = False) -> tuple[bool, int]:
    """Prints each check: (whether one failed, how many had nothing to look at so far)."""
    records = make_records(ctx.dump_dir)
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        rows, times, refused, missing = unit.everything(), unit.times(), unit.refused(), missing_in(unit)
    waits = not_begun(rows, results, records, times)
    for r in results:
        print(as_commands_for(ROOT, f"NOT YET: {r.name}, nothing was checked here; {waits[r.name]}" if r.name in waits else r.format()))
    if any(r.empty and not r.ok and r.name not in waits for r in results) and (why := why_unread(records)):
        print(f"WARN the history of this knowledge base could not be read, so what is empty counts as lost: {one_line(why)}")
    try:
        idle = idle_settings(ctx.fs, str(REPO_ROOT / "kag.yaml"), str(ctx.kb_dir / "kag.yaml"))
    except (OSError, ValueError) as exc:
        idle = {}
        print(f"WARN kag.yaml could not be read: {one_line(str(exc))}")
    for file, key, reason in refused:
        print(f"REFUSED {one_line(mask_values(f'{file} {key}: {reason}'))}")
    if missing:
        print(f"WARN {missing.sentence(str(ctx.kb_dir))}")
    for said in ctx.cfg.unread:
        print(f"WARN {one_line(mask_values(f'{ctx.kb_dir}{os.sep}kb.toml: {said}'))}")
    if not local_columns(ctx.cfg.codec, "chunk"):
        print(as_commands_for(ROOT, f"NOTE the SQL files of this wiki hold the text of its passages ({ctx.cfg.codec}). It works on as it is; to take the text out: "
              f"uv run scripts/migrate.py --format --kb {quoted(str(ctx.kb_dir))}"))
    for path, names in idle.items():
        print(f"WARN {one_line(path)} holds settings that change nothing: {one_line(', '.join(names))}. Take them out; the models of the agents "
              "stand in agent-src/models.toml")
    for said in linked_lines(ctx, rows):
        print(said)
    for source, document, kind, count in stored_personal(rows.table("chunk"), ctx.cfg.personal):
        print(f"NOTE personal data in source {source!r}: {one_line(document)}: {looks_like(kind)}, {count} found")
    if offline:
        own_names = sorted(str(s["name"]) for s in own_sources(rows.table("source")))
        tail = f": {', '.join(own_names)}" if own_names else ""
        print(f"WARN --offline: skipped source checks ({len(own_names)} source(s) unchecked{tail})")
    else:
        _print_copies(ctx, rows)
        _print_not_in_git(ctx, rows)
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


def _print_not_in_git(ctx: KBContext, rows: Rows) -> None:
    """Where the files of the wiki hold no text, a passage of an uncommitted file reaches nobody else."""
    kb = ctx.kb_dir.resolve()
    if "text" not in local_columns(ctx.cfg.codec, "chunk") or not any((folder / ".git").exists() for folder in (kb, *kb.parents)):
        return

    def read_in_place(place: str) -> bool:
        return not place.startswith(("http://", "https://")) and is_inside(kb, Path(place)) and Path(place).is_dir()

    try:
        found = files_not_in_git(ctx.fs, rows, str(ctx.kb_dir), read_in_place, GitVersionControl().not_committed)
    except (NotAccepted, RuntimeError, OSError) as exc:
        print(f"WARN could not see whether git has the files of this wiki's sources: {one_line(shown(exc, 200))}")
        return
    for name, count in found:
        print(one_line(mask_values(
            f"WARN 소스 '{name}'의 파일 {count}개가 git에 없습니다. 이 위키를 받는 사람에게는 그 글이 없습니다. "
            f"(source '{name}' lies in this wiki's repository, and {count} of its files are not in git; others will not have their text.)")))


def check_kb(
    ctx: KBContext, gate: str | None = None, *, offline: bool = False,
    baseline_path: str | None = None, save_baseline_path: str | None = None, show_hygiene: bool = False,
) -> int:
    """Print the checks of a loaded KB; the exit code."""
    results = check_results(ctx, gate, offline=offline)
    if save_baseline_path:
        Path(save_baseline_path).write_text(
            json.dumps(baseline_entries(results), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    if baseline_path:
        loaded = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
        known, fresh = split_against_baseline(results, loaded)
        print_checks(ctx, results, offline=offline)
        for item in known:
            print(f"KNOWN {item.name}: {item.detail}")
        if fresh:
            print(f"NEW failures: {len(fresh)}")
            return 1
        print(f"ok baseline: 0 new failures ({len(known)} known)")
        return 0
    failed, _ = print_checks(ctx, results, offline=offline)
    if show_hygiene:
        with ctx.codec.look(str(ctx.dump_dir)) as unit:
            rows = unit.everything()
        orphans = find_orphans(rows)
        dups = find_duplicate_locators(rows)
        print(f"hygiene orphans={len(orphans)} duplicate_locators={len(dups)}")
        for nid in orphans[:20]:
            print(f"  orphan: {nid}")
        for place, keys in dups[:20]:
            print(f"  duplicate: {place} -> {', '.join(keys)}")
    return int(failed)


@closes_snapshots("check")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run KB verification checks C1-C22.")
    add_kb_option(parser)
    parser.add_argument("--gate", choices=["merge"], help="also fail when an index is behind its source")
    parser.add_argument("--offline", "--no-fetch", dest="offline", action="store_true", help="Check local dumps and index only without reading git sources")
    parser.add_argument("--baseline", default=None, help="JSON baseline file; fail only on newly introduced failures")
    parser.add_argument("--save-baseline", default=None, help="Save current failed checks as a JSON baseline file")
    parser.add_argument("--hygiene", action="store_true", help="Also list orphan nodes and duplicate-locator rows")
    args = parser.parse_args(argv)
    if args.offline and args.gate == "merge":
        parser.error("--offline cannot be used with --gate merge")

    try:
        ctx = load_kb_context(args.kb, sources="skip" if args.offline else "read")
    except FileNotFoundError:
        print(pack_valid(None).format())
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL C1_pack_valid {exc}")
        return 1

    code = check_kb(
        ctx, args.gate, offline=args.offline,
        baseline_path=args.baseline, save_baseline_path=args.save_baseline, show_hygiene=args.hygiene,
    )
    if args.offline:
        print("WARN push check: skipped (--offline)")
    elif said := missing_push_check(ctx.kb_dir):
        print(as_commands_for(ROOT, said))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
