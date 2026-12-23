"""CLI: uv run [--extra map] scripts/migrate.py [--kb DIR] [--ids [--apply] [--resolve ...]]

`--extra map` brings the parsers that find the new ids of hand-written rows about Java, PHP and
TypeScript code; without it those rows are held and the output says so.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.application.migrate_uc import apply_pending_migrations, migrate_ids  # noqa: E402
from scripts._wiring import (  # noqa: E402
    KBContext,
    closes_snapshots,
    load_kb_context,
    make_code_analyzers,
    make_definition_reader,
    make_evidence_adapters,
    make_vcs_by_kind,
    report_refused,
)


def _parse_resolve(values: list[str]) -> dict[str, list[str]]:
    chosen: dict[str, list[str]] = {}
    for value in values:
        key, separator, new_id = value.rpartition("=")
        if not separator or not key or not new_id:
            raise ValueError(f"--resolve wants <row_key>=<new id>, got {value!r}")
        chosen.setdefault(key, []).append(new_id)
    return chosen


def _parse_paths(values: list[str]) -> tuple[tuple[str, str, str], ...]:
    moves = []
    for value in values:
        source, colon, paths = value.partition(":")
        old, equals, new = paths.partition("=")
        if not (source and colon and old and equals and new):
            raise ValueError(f"--resolve-path wants <source>:<old path>=<new path>, got {value!r}")
        moves.append((source, old, new))
    return tuple(moves)


def _migrate_ids(ctx: KBContext, args: argparse.Namespace) -> int:
    git = make_vcs_by_kind()["code"]
    res = migrate_ids(
        ctx.fs,
        LocalFS(ROOT),
        ctx.codec,
        ctx.pack,
        git,
        git,
        make_evidence_adapters(ctx.kb_dir)["code"],
        make_code_analyzers(ctx.pack),
        kb_dir=str(ctx.kb_dir),
        dump_dir=str(ctx.dump_dir),
        apply=args.apply,
        resolve=_parse_resolve(args.resolve),
        resolve_paths=_parse_paths(args.resolve_path),
        hold_unreadable=frozenset(args.hold_unreadable),
        definitions=make_definition_reader(),
    )
    if res.refused:
        print(f"FAIL migrate --ids refused={len(res.refused)} (nothing written; fix the source and rerun)")
        return report_refused(res.refused)
    if not res.ok:
        for err in res.errors:
            print(f"FAIL migrate --ids {err}", file=sys.stderr)
        return res.exit_code
    for key, reason in sorted(res.held.items()):
        print(f"held: {key} ({reason})")
    if res.held:
        print("to choose, add --resolve '<row>=<new id>'; the relations of a function follow the choice made for it")
    for label, items in (("lowered", res.lowered), ("deleted", res.deleted), ("replaced", res.replaced)):
        for item in items:
            print(f"{label}: {item}")
    for old, new in sorted(res.moved.items()):
        print(f"moved: {old} -> {new}")
    names = ("mapped", "merged", "regenerated", "deleted")
    # `held` counts the lines above, as C2 of check.py does; the others count evidence and reviews too.
    counts = " ".join([*(f"{name}={res.outcomes.get(name, 0)}" for name in names), f"held={len(res.held)}"])
    head = "ok migrate --ids applied" if args.apply else "preview migrate --ids changes"
    print(f"{head}={res.applied} {counts}")
    if res.table_path:
        print(f"table: {res.table_path}")
    if not args.apply:
        print("nothing written; rerun with --apply")
    return 0


@closes_snapshots("migrate")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply pending pack migrations, or re-key old code node ids.")
    parser.add_argument("--kb", default="kb", help="KB directory")
    parser.add_argument("--ids", action="store_true", help="Move pre-0.2.0 code node ids (preview by default)")
    parser.add_argument("--apply", action="store_true", help="With --ids: write the result")
    parser.add_argument("--resolve", action="append", default=[], metavar="ROW_KEY=NEW_ID", help="Choose for a held row")
    parser.add_argument("--resolve-path", action="append", default=[], metavar="SOURCE:OLD=NEW", help="A file moved")
    parser.add_argument(
        "--hold-unreadable",
        action="append",
        default=[],
        metavar="SOURCE",
        help="Keep rows of commits that are gone for good under the old id",
    )
    args = parser.parse_args(argv)

    try:
        ctx = load_kb_context(args.kb, sources="read" if args.ids else "skip")
        if args.ids:
            return _migrate_ids(ctx, args)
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
