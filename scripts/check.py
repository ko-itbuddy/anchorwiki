"""CLI: uv run scripts/check.py [--kb DIR] [--gate merge | --as-merged [--may-be-unread SOURCE]]

A line starts with ok, WARN, NOT YET or FAIL; only FAIL gives exit code 1. NOT YET is a check without anything to look at,
because this KB never had such a row; where it once had one, by the git history of the KB, it is a FAIL. An index older than the files of its
source, and groups older than the rows they were made from, are a warning, and a failure with `--gate merge`.

`--gate merge` first makes a new SQLite from the SQL files alone: a row that breaks a rule, or a file that SQLite writes otherwise, ends
the check with its file and line. `--as-merged` is what a server runs on the result of a merge (`init.py --ci` writes its file): it also
makes the search database, and counts the evidence whose original cannot be read as NOT LOOKED AT. That fails, unless `--may-be-unread`
names the source.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from collections.abc import Collection, Mapping
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("check", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.accepted_lines import read_accepted  # noqa: E402
from gungye_wiki.adapters.vcs.git_env import NotAccepted  # noqa: E402
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.adapters.vcs.inside import in_same_repository, is_inside  # noqa: E402
from gungye_wiki.adapters.vcs.trust import shown  # noqa: E402
from gungye_wiki.adapters.cache.left_text import database_copies  # noqa: E402
from gungye_wiki.adapters.lasting_places import not_lasting  # noqa: E402
from gungye_wiki.adapters.log_rows import lessons_read  # noqa: E402
from gungye_wiki.adapters.lsp.catalog import pinned_versions  # noqa: E402
from gungye_wiki.adapters.program import as_commands_for  # noqa: E402
from gungye_wiki.adapters.store.made_anew import faults_of_files, line_of_key, merge_hint_for  # noqa: E402
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.application.config_uc import idle_settings  # noqa: E402
from gungye_wiki.application.documents_behind_uc import DocumentReading  # noqa: E402
from gungye_wiki.application.check_uc import CheckResult, copied_originals, files_not_in_git, run_checks, stored_personal  # noqa: E402
from gungye_wiki.application.hygiene_uc import baseline_entries, find_duplicate_locators, find_orphans, split_against_baseline  # noqa: E402
from gungye_wiki.application.missing_text_uc import missing_in  # noqa: E402
from gungye_wiki.application.update_uc import not_begun, why_unread  # noqa: E402
from gungye_wiki.application.sources import own_sources, resolve_source  # noqa: E402
from gungye_wiki.application.unstored_docs_uc import notice, unstored_docs  # noqa: E402
from gungye_wiki.domain.checks import pack_valid  # noqa: E402
from gungye_wiki.domain.imported_sieve import summary as sieve_summary  # noqa: E402
from gungye_wiki.domain.lesson_files import LESSONS  # noqa: E402
from gungye_wiki.domain.model import Rows, local_columns  # noqa: E402
from gungye_wiki.domain.redaction import mask_values  # noqa: E402
from gungye_wiki.domain.shell_words import quoted  # noqa: E402
from gungye_wiki.domain.source_state import is_read  # noqa: E402
from gungye_wiki.domain.told import one_line  # noqa: E402
from gungye_wiki.domain.personal_data import looks_like  # noqa: E402
from gungye_wiki.domain.read_once import doubles, nests  # noqa: E402
from scripts._imported_sieve import counts as sieve_counts, findings as sieve_findings  # noqa: E402
from scripts._linked import linked_lines  # noqa: E402
from scripts._log_doubles import notes_of_check  # noqa: E402
from scripts._wiring import (  # noqa: E402
    REPO_ROOT,
    KBContext,
    add_kb_option,
    closes_snapshots,
    codec_apart,
    load_kb_context,
    make_evidence_adapters,
    make_projections,
    make_records,
    make_vcs_by_kind,
    source_reading,
)
from scripts.push_check import missing_push_check  # noqa: E402

COPIES_SHOWN = 20
FAULTS_SHOWN = 20


def check_results(
    ctx: KBContext, gate: str | None = None, unreached: Mapping[str, str] | None = None, *, offline: bool = False,
    may_be_unread: Collection[str] = (),
) -> list[CheckResult]:
    """Every check of a loaded KB."""
    results = _rows_and_sources_checks(ctx, gate, unreached, offline=offline, may_be_unread=may_be_unread)
    return results if offline else results + _read_once(ctx)


def _read_once(ctx: KBContext) -> list[CheckResult]:
    """C24, a warning: sources that read the same thing. Nothing is taken out by itself; no name of a file is printed."""
    with ctx.codec.look(str(ctx.dump_dir), "source") as unit:
        rows = own_sources(unit.find("source"))
    places = [one for row in rows if (one := source_reading(ctx, row, files=False))]
    close = {one.name for one in places for other in places if one.name != other.name and nests(one.places, other.places)}
    found = doubles([one for row in rows if row["name"] in close and (one := source_reading(ctx, row))])
    said = [
        f"{one.newer!r} reads {f'{one.files} file(s)' if one.files else 'the folder'} that {one.older!r} reads; to keep one of them: "
        f"uv run scripts/add_source.py {quoted(one.newer)} --remove --kb {quoted(str(ctx.kb_dir))}"
        for one in found
    ]
    return [CheckResult("C24_read_once", True, "; ".join(said), warning=True)] if said else []


def _rows_and_sources_checks(
    ctx: KBContext, gate: str | None, unreached: Mapping[str, str] | None, *, offline: bool, may_be_unread: Collection[str],
) -> list[CheckResult]:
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
            defer_promotion=ctx.cfg.defer_promotion,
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
        defer_promotion=ctx.cfg.defer_promotion,
        own_reader=ctx.cfg.own_reader,
        server_versions=pinned_versions(),
        unreached=unread,
        peers=ctx.peers,
        now=ctx.clock.now(),
        grouper=ctx.cfg.grouper,
        folders=ctx.folders,
        may_be_unread=may_be_unread,
        lessons_read=lessons_read(ctx.kb_dir),
        documents=DocumentReading(
            readers=make_vcs_by_kind(ctx.kb_dir), accepted_lines=read_accepted(ctx.kb_dir), not_kept=ctx.untracked,
            unseen={**unseen, **unread},
        ),
    )


def print_checks(ctx: KBContext, results: Collection[CheckResult], *, offline: bool = False) -> tuple[bool, int]:
    """Prints each check: (whether one failed, how many had nothing to look at so far)."""
    records = make_records(ctx.dump_dir)
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        rows, times, refused, missing, deleted = unit.everything(), unit.times(), unit.refused(), missing_in(unit), unit.deletions().keys()
    waits = not_begun(rows, results, records, times)
    waits = {name: step.replace("<dir>", quoted(str(ctx.kb_dir))) for name, step in waits.items()}
    failed = [r for r in results if not r.ok and r.name not in waits]
    # A wiki that holds nothing: one line says it and what comes next, in place of a FAIL of each check.
    nothing = all(r.detail.startswith("empty input") for r in failed) and {"C3", "C5", "C6"} <= {r.name.partition("_")[0] for r in failed}
    if nothing:
        kb_q = quoted(str(ctx.kb_dir))
        print(as_commands_for(ROOT, f"FAIL empty input: there is nothing in this wiki yet. Next: uv run scripts/add_source.py NAME FOLDER --kind KIND --kb {kb_q}, "
                                    f"then uv run scripts/update.py --kb {kb_q}"))
    for r in results:
        if nothing and r in failed:
            continue
        said = f"NOT YET: {r.name}, nothing was checked here; {waits[r.name]}" if r.name in waits else r.format()
        print(as_commands_for(ROOT, said.replace("<dir>", quoted(str(ctx.kb_dir)))))
    if any(r.empty and not r.ok and r.name not in waits for r in results) and (why := why_unread(records)):
        print(f"WARN the history of this knowledge base could not be read, so what is empty counts as lost: {one_line(why)}")
    try:
        idle = idle_settings(ctx.fs, str(REPO_ROOT / "kag.yaml"), str(ctx.kb_dir / "kag.yaml"))
    except (OSError, ValueError) as exc:
        idle = {}
        print(f"WARN kag.yaml could not be read: {one_line(str(exc))}")
    for file, key, reason in refused:
        place = line_of_key(ctx.dump_dir, file, key, ctx.cfg.codec)
        hint = merge_hint_for(reason, ctx.cfg.codec, quoted(str(ctx.kb_dir)))
        print(f"REFUSED {one_line(mask_values(f'dumps/{place} {key}: {reason}{hint}'))}")
    if missing:
        print(f"WARN {missing.sentence(str(ctx.kb_dir))}")
    if copies := database_copies(ctx.kb_dir):
        size = sum(path.stat().st_size for path in copies) / 1_000_000
        print(f"WARN {len(copies)} older copies of the database, {size:.1f} MB, lie in {ctx.kb_dir} and hold text of the wiki as it was "
              "(kb.db-legacy-*, kb.db-recovery-*): delete them when nothing is missing")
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
    _print_passing(ctx, rows)
    if offline:
        own_names = sorted(str(s["name"]) for s in own_sources(rows.table("source")))
        tail = f": {', '.join(own_names)}" if own_names else ""
        print(f"WARN --offline: skipped source checks ({len(own_names)} source(s) unchecked{tail})")
    else:
        if message := notice(unstored_docs(ctx.fs, ctx.codec, ctx.pack, make_vcs_by_kind(ctx.kb_dir),
                                           str(ctx.kb_dir), str(ctx.dump_dir), ctx.cfg.personal, ctx.unseen())):
            print(f"WARN {message}")
        _print_copies(ctx, rows)
        _print_not_in_git(ctx, rows)
        for said in notes_of_check(ctx, rows, deleted):
            print(f"NOTE {one_line(said)}")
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


def _print_passing(ctx: KBContext, rows: Rows) -> None:
    """Warnings only, and nothing is changed: the sources whose folder is cleared away, each with the command that names another one."""
    for raw in own_sources(rows.table("source")):
        name, kind = str(raw["name"]), str(raw["kind"])
        if "://" in str(raw["location"]) or not is_read(raw):
            continue
        # The registered folder, not the copy that this command reads from, which lies among temporary files.
        refused = not_lasting(Path(ctx.fs.place_here(str(ctx.kb_dir), str(raw["location"]))), ctx.kb_dir)
        if refused is None:
            continue
        main_clone = quoted(str(refused.main)) if refused.main else quoted("<folder>")
        if kind == LESSONS:
            command = f"uv run scripts/log.py files remove {quoted(name)} --kb {quoted(str(ctx.kb_dir))}, then: uv run scripts/log.py files add {main_clone} --project <project> --kb {quoted(str(ctx.kb_dir))}"
        else:
            command = f"uv run scripts/add_source.py {quoted(name)} {main_clone} --kind {quoted(kind)} --move --kb {quoted(str(ctx.kb_dir))}"
        print(one_line(mask_values(f"WARN source '{name}': {refused.why}. Then: {command}")))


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
    ctx: KBContext, gate: str | None = None, unreached: Mapping[str, str] | None = None, *, offline: bool = False,
    baseline_path: str | None = None, save_baseline_path: str | None = None, show_hygiene: bool = False,
    may_be_unread: Collection[str] = (),
) -> int:
    """Print the checks of a loaded KB; the exit code."""
    results = check_results(ctx, gate, unreached, offline=offline, may_be_unread=may_be_unread)
    print(sieve_summary(sieve_counts(sieve_findings(ctx, offline=offline))))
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
        orphans = find_orphans(rows, ctx.pack)
        dups = find_duplicate_locators(rows)
        print(f"hygiene orphans={len(orphans)} duplicate_locators={len(dups)}")
        for nid in orphans[:20]:
            print(f"  orphan: {nid}")
        for place, keys in dups[:20]:
            print(f"  duplicate: {place} -> {', '.join(keys)}")
    return int(failed)


def files_are_whole(kb: str) -> bool:
    """C23, before everything else: where something is wrong here, the other checks would read rows that another computer does not get."""
    ctx = load_kb_context(kb, sources="skip")
    faults = faults_of_files(codec_apart(ctx), ctx.dump_dir, ctx.cfg.codec)
    for fault in faults[:FAULTS_SHOWN]:
        said_fault = f"dumps/{fault}".replace("<dir>", quoted(str(ctx.kb_dir)))
        print(as_commands_for(ROOT, f"FAIL {one_line(mask_values(said_fault))}"))
    said = (f"{len(faults)} place(s) in the SQL files, named above; nothing else was checked" if faults
            else "a new SQLite takes every row and writes the same files")
    print(CheckResult("C23_files_made_anew", not faults, said).format())
    return not faults


def _build(ctx: KBContext) -> bool:
    """The search database, when the texts of the passages have been read from the originals that are here."""
    made = build_kb(ctx.codec, ctx.store, ctx.clock, str(ctx.dump_dir), ctx.pack, personal=ctx.cfg.personal)
    for error in made.errors or []:
        print(as_commands_for(ROOT, f"FAIL build {one_line(mask_values(error.replace('<dir>', quoted(str(ctx.kb_dir)))))}"))
    return made.ok


def _say_not_looked_at(ctx: KBContext, may_be_unread: Collection[str]) -> bool:
    """Counts the evidence whose original is not here. False: a name is given that no source has."""
    with ctx.codec.look(str(ctx.dump_dir), "source", "evidence") as unit:
        names, cited = {str(s["name"]) for s in own_sources(unit.find("source"))}, Counter(str(row["source"]) for row in unit.find("evidence"))
    if unread := {**ctx.unseen(), **ctx.unreached}:
        print(f"NOT LOOKED AT: {sum(cited[name] for name in unread)} of {sum(cited.values())} piece(s) of evidence. Nobody compared them with the original:")
        for name, why in sorted(unread.items()):
            fails = "" if name in may_be_unread else f". This fails. Give this computer the original, or let it be unread: --may-be-unread {quoted(name)}"
            print(f"  source {one_line(name)!r}: {cited[name]}, {one_line(mask_values(why))}{fails}")
    if unknown := sorted(set(may_be_unread) - names):
        print(f"FAIL --may-be-unread names no source of this knowledge base: {one_line(', '.join(unknown))}")
    return not unknown


def _light(kb: str) -> int:
    from gungye_wiki.adapters.codec.light_check import check_merged
    from gungye_wiki.adapters.program import version_in

    try:
        matched = check_merged(Path(kb), version_in(ROOT), base_ref=os.environ.get("GUNGYE_WIKI_BASE_REF", ""))
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"FAIL light check: {one_line(mask_values(str(exc)))}")
        return 1
    if not matched:
        print("WARN local check stamp is missing or does not match these dumps")
    print("ok light check")
    return 0


def _stamp(kb: Path) -> int:
    from gungye_wiki.adapters.codec.compression import write_text_atomically
    from gungye_wiki.adapters.codec.light_check import STAMP, stamp_text
    from gungye_wiki.adapters.program import version_in

    try:
        write_text_atomically(kb / STAMP, stamp_text(kb, version_in(ROOT)))
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"FAIL local check stamp: {one_line(mask_values(str(exc)))}")
        return 1
    print(f"ok local check stamp {kb / STAMP}")
    return 0


@closes_snapshots("check")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run KB verification checks C1-C23.")
    add_kb_option(parser, reads=True)
    parser.add_argument("--gate", choices=["merge"], help="also fail when an index is behind its source, or the SQL files are not whole")
    parser.add_argument("--as-merged", action="store_true", help="What a server runs on the result of a merge: --gate merge, with the search database made first")
    parser.add_argument("--stamp", action="store_true", help="Write an advisory record after a successful full check")
    parser.add_argument("--light", action="store_true", help="Check the merged files without rebuilding the search database")
    parser.add_argument("--may-be-unread", action="append", default=[], metavar="SOURCE",
                        help="With --as-merged: this source fails nothing when its original cannot be read here; its evidence is counted as not looked at")
    parser.add_argument("--offline", "--no-fetch", dest="offline", action="store_true", help="Check local dumps and index only without reading git sources")
    parser.add_argument("--baseline", default=None, help="JSON baseline file; fail only on newly introduced failures")
    parser.add_argument("--save-baseline", default=None, help="Save current failed checks as a JSON baseline file")
    parser.add_argument("--hygiene", action="store_true", help="Also list orphan nodes and duplicate-locator rows")
    args = parser.parse_args(argv)
    if args.may_be_unread and not args.as_merged:
        parser.error("--may-be-unread belongs to --as-merged")
    if args.stamp and (args.light or args.offline):
        parser.error("--stamp requires a full check")
    if not args.stamp and (args.light or (args.as_merged and os.environ.get("GUNGYE_WIKI_LIGHT_CHECK") == "1")):
        return _light(args.kb)
    gate = "merge" if args.as_merged or args.stamp else args.gate
    if args.offline and gate == "merge":
        parser.error("--offline cannot be used with --gate merge or --as-merged")

    try:
        if gate == "merge" and not files_are_whole(args.kb):
            return 1
        ctx = load_kb_context(args.kb, sources="skip" if args.offline else "read", unreached={} if args.as_merged or args.stamp else None)
    except FileNotFoundError:
        print(pack_valid(None).format())
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL C1_pack_valid {exc}")
        return 1

    try:
        if (args.as_merged or args.stamp) and not _build(ctx):
            return 1
        code = check_kb(
            ctx, gate, {**ctx.unseen(), **ctx.unreached} if args.as_merged or args.stamp else None, offline=args.offline, may_be_unread=args.may_be_unread,
            baseline_path=args.baseline, save_baseline_path=args.save_baseline, show_hygiene=args.hygiene,
        )
    except ValueError as exc:
        print(as_commands_for(ROOT, f"FAIL C2_dump_format {one_line(mask_values(str(exc).replace('<dir>', quoted(str(ctx.kb_dir)))))}"))
        return 1
    if (args.as_merged or args.stamp) and not _say_not_looked_at(ctx, args.may_be_unread):
        return 1
    if args.stamp and not code:
        return _stamp(ctx.kb_dir)
    if args.as_merged:
        return code
    if args.offline:
        print("WARN push check: skipped (--offline)")
    elif said := missing_push_check(ctx.kb_dir):
        print(as_commands_for(ROOT, said))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
