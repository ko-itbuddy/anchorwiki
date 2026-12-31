"""CLI: uv run scripts/promote.py ROW_KEY [--kb DIR]"""

from __future__ import annotations

import argparse
from collections import Counter
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("promote", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.application.base_uc import binding_problem  # noqa: E402
from gungye_wiki.application.evidence_gate_uc import stale_evidence  # noqa: E402
from gungye_wiki.application.promote_uc import media_only_problem  # noqa: E402
from gungye_wiki.application.proof_uc import CitedCode, host_problem, kept_call_problem  # noqa: E402
from gungye_wiki.application.review_uc import _refused, _unproven, hand_problem, import_problem, promote_row, told_of_sessions, why_no_ai  # noqa: E402
from gungye_wiki.domain.row_hash import compute_row_sha256, parse_row_key  # noqa: E402
from gungye_wiki.domain.node_id import evidence_by_key  # noqa: E402
from gungye_wiki.domain.model import REVIEWABLE_TABLES  # noqa: E402
from gungye_wiki.domain.row_hash import checked_by_person, latest_verdicts, row_key_for_row  # noqa: E402
from gungye_wiki.domain.writer_rules import fills_no_gap  # noqa: E402
from scripts._wiring import KBContext, add_kb_option, closes_snapshots, load_kb_context, make_evidence_adapters, named_row  # noqa: E402


def _preflight(ctx: KBContext, row_key: str) -> list[str]:
    """Run the evidence and semantic checks used before the promotion gateway."""
    problems: list[str] = []
    with ctx.codec.look(str(ctx.dump_dir), "evidence") as unit:
        evidence = unit.find("evidence", row_key=row_key)
    if reason := media_only_problem(evidence, ctx.pack):
        problems.append(reason)
    checkable = [item for item in evidence if ctx.pack.adapter_of(str(item.get("kind") or "")) != "media"]
    for problem in stale_evidence(ctx.fs, ctx.codec, ctx.pack, make_evidence_adapters(ctx.kb_dir), checkable,
                                  kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir)):
        problems.append(str(problem))
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        rows = unit.everything()
        binding = next((n for n in rows.table("node") if f"node:{n['id']}" == row_key), None)
        host = ""
        if binding is not None and binding["type"] == "binding":
            adapter = make_evidence_adapters(ctx.kb_dir)["code"]
            host = host_problem(binding, evidence, CitedCode(ctx.fs, rows, ctx.pack, adapter, str(ctx.kb_dir)))
        if problem := binding_problem(ctx.fs, rows, str(ctx.kb_dir), binding, row_key in checked_by_person(rows), host):
            problems.append(str(problem))
        edge = next((e for e in rows.table("edge") if row_key_for_row("edge", e) == row_key), None)
        if edge is not None and edge["rel"] == "calls" and row_key not in checked_by_person(rows) and fills_no_gap(rows, ctx.pack, edge):
            code = CitedCode(ctx.fs, rows, ctx.pack, make_evidence_adapters(ctx.kb_dir)["code"], str(ctx.kb_dir))
            if problem := kept_call_problem(edge, evidence, evidence_by_key(rows), code):
                problems.append(str(problem))
        table, pk = parse_row_key(row_key)
        target = rows.get(table, pk)
        evidence_rows = [item for item in rows.table("evidence") if item["row_key"] == row_key]
        reviews = [review for review in rows.table("review") if review["row_key"] == row_key]
        refused_problem = (
            _refused(row_key, reviews, compute_row_sha256(table, target, evidence_rows))
            if target is not None else ""
        )
        if refused_problem:
            problems.append(str(refused_problem))
        by_person = row_key in checked_by_person(rows)
        taken_over = import_problem(rows, ctx.pack, row_key, evidence_rows) if not by_person else ""
        if taken_over:
            problems.append(taken_over)
        latest = latest_verdicts(rows).get(row_key)
        if latest is None or latest.get("verdict") != "pass":
            if not (refused_problem or taken_over):
                problems.append(f"{row_key}: latest independent review verdict is not pass")
        elif target is None:
            problems.append(f"row not found: {row_key}")
        else:
            if problem := hand_problem(rows, ctx.pack, table, target):
                problems.append(str(problem))
            if not by_person and not taken_over and (problem := why_no_ai(rows, table, target, evidence_rows)):
                problems.append(str(problem))
            if problem := _unproven(table, row_key, evidence_rows, not evidence_rows and by_person):
                problems.append(str(problem))
    return problems


@closes_snapshots("promote")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Promote a reviewed row to confirmed.")
    parser.add_argument("row_key", nargs="*", help="Canonical row key(s)")
    parser.add_argument("--all-passed", action="store_true", help="promote every unpromoted row whose latest review passed")
    parser.add_argument("--dry-run", action="store_true", help="show eligible and refused rows without writing")
    add_kb_option(parser)
    args = parser.parse_args(argv)

    try:
        ctx = load_kb_context(args.kb)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL promote {exc}", file=sys.stderr)
        return 1

    if args.all_passed and args.row_key:
        parser.error("--all-passed cannot be combined with row keys")
    if not args.all_passed and not args.row_key:
        parser.error("provide one or more row keys, or --all-passed")
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        rows = unit.everything()
        if args.all_passed:
            keys = [key for key, verdict in latest_verdicts(rows).items()
                    if verdict.get("verdict") == "pass" and any(
                        key == row_key_for_row(table, row) and row.get("confidence") != "confirmed"
                        for table in REVIEWABLE_TABLES for row in rows.table(table))]
        else:
            keys = []
            for raw in args.row_key:
                key = named_row(ctx, raw, ("promote.py", argv), key=True)
                if key is None:
                    return 2
                keys.append(key)
    refused = 0
    reason_counts: Counter[str] = Counter()
    failures: list[str] = []
    for key in keys:
        with ctx.codec.locked(str(ctx.dump_dir)):
            problems = _preflight(ctx, key)
            res = None if problems or args.dry_run else promote_row(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows, key)
        if problems:
            refused += 1
            reason_counts.update(problems)
            failures.extend(f"refused {key}: {problem}" for problem in problems)
            continue
        if args.dry_run:
            print(f"would promote {key}")
            continue
        if res is not None and not res.ok:
            refused += 1
            reason_counts.update([str(res.error)])
            failures.append(f"refused {key}: {res.error}")
            continue
        print(f"ok promote {key} confidence=confirmed")
        if said := told_of_sessions(ctx.codec, str(ctx.dump_dir), key):
            print(said)
    for failure in failures:
        print(f"FAIL promote {failure}", file=sys.stderr)
    if args.dry_run:
        counts = ", ".join(f"{reason}={count}" for reason, count in sorted(reason_counts.items())) or "none"
        print(f"dry-run: promotable={len(keys)-refused} refused={refused}; reasons={counts}; no writes")
    return 1 if refused else 0


if __name__ == "__main__":
    raise SystemExit(main())
