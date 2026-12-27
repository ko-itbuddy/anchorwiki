"""CLI: uv run scripts/pack.py new NAME | lint PATH | add PATH --kb DIR | remove NAME --kb DIR"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("pack", packages=True)  # before an import that such a Python cannot do

from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.fs import LocalFS, with_packs  # noqa: E402
from kagkit.adapters.program import as_commands_for  # noqa: E402
from kagkit.application.kb_packs_uc import add_pack, remove_pack  # noqa: E402
from kagkit.domain.pack_merge import merge_packs  # noqa: E402
from kagkit.domain.pack_schema import Pack  # noqa: E402
from kagkit.domain.shell_words import quoted  # noqa: E402
from scripts._output import plain_output  # noqa: E402
from scripts._wiring import add_kb_option, load_kb_context, make_first, open_packs, pack_as_written, resolve_pack_path  # noqa: E402
from kagkit.application.pack_service import create_pack, lint_pack_at, pack_warnings_at  # noqa: E402

_WORK_LOG = "work-log"


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create or lint a domain pack.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_new = sub.add_parser("new", help="Scaffold a new domain pack")
    p_new.add_argument("name", help="Pack name (e.g. my-domain)")
    p_new.add_argument("--dest", default=None, help="Destination directory (default: packs/<name>)")

    p_lint = sub.add_parser("lint", help="Lint a domain pack")
    p_lint.add_argument("path", help="Path to pack directory")

    p_add = sub.add_parser("add", help="Add a pack to a KB that exists; no stored fact changes unless you are told so first")
    p_add.add_argument("path", help="Pack folder, e.g. packs/jira-tickets")
    p_add.add_argument("--apply", action="store_true", help="Go on although confirmed facts will need a new review")
    add_kb_option(p_add)
    p_remove = sub.add_parser("remove", help="Take a pack out of a KB; refused while a fact needs it")
    p_remove.add_argument("name", help="Name of the pack, e.g. jira-tickets")
    add_kb_option(p_remove)

    args = parser.parse_args(argv)
    loader = TomlPackLoader()

    if args.cmd == "new":
        dest = args.dest or str(ROOT / "packs" / args.name)
        try:
            create_pack(loader, args.name, dest)
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL pack new {exc}", file=sys.stderr)
            return 1
        print(f"ok pack new {dest}")
        return 0

    if args.cmd == "lint":
        ok, errors = lint_pack_at(loader, args.path)
        if not ok:
            for err in errors:
                print(f"FAIL pack lint {err}")
            return 1
        for warning in pack_warnings_at(loader, args.path):
            print(f"WARN pack lint {warning}")
        print(f"ok pack lint {args.path}")
        return 0

    if args.cmd == "add":
        return _add(loader, args)
    if args.cmd == "remove":
        return _remove(loader, args)

    return 2


def _merged(parts: Sequence[Pack], new: Pack, loader: TomlPackLoader) -> Pack:
    try:
        return merge_packs([*parts, new], loader.catalogue())
    except ValueError as exc:
        if _WORK_LOG not in {p.name for p in (*parts, new)}:
            raise
        command = as_commands_for(ROOT, f"uv run scripts/log.py add done {quoted('[project] what you did')}")
        raise ValueError(f"{exc}\nThe work log is a wiki of its own, beside the others. This writes into it from any folder: {command}") from exc


def _add(loader: TomlPackLoader, args: argparse.Namespace) -> int:
    try:
        ctx = load_kb_context(args.kb, sources="skip")
        kb_dir, place = Path(ctx.kb_dir), resolve_pack_path(args.path, Path(ctx.kb_dir))
        parts, new = ctx.pack.parts or (ctx.pack,), loader.load(str(place), beside=True)
        if new.name in {p.name for p in parts}:
            raise ValueError(f"the KB has the pack {new.name!r} already")
        fs = LocalFS(ROOT)
        named = (*fs.read_kb_config(str(kb_dir)).pack, pack_as_written(place, kb_dir))
        merged = _merged(parts, new, loader)
        codec = ctx.codec.checked_by(make_first(ctx.cfg, kb_dir, merged))  # the rows of this write follow the new pack
        done = add_pack(
            fs, codec, ctx.clock, kb_dir=str(kb_dir), dump_dir=str(ctx.dump_dir), merged=merged, renamed=lambda text: with_packs(text, named), apply=args.apply)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL pack add {exc}", file=sys.stderr)
        return 1
    lowered = ", ".join(f"{kind} ({count})" for kind, count in sorted(done.lowered.items()))
    if done.error:
        print(f"FAIL pack add {done.error}", file=sys.stderr)
        return 1
    if not done.written:
        print(f"nothing written: the changes of {new.name} make these confirmed facts unconfirmed: {lowered}. Go on with --apply")
        return 1
    print(f"ok pack add {new.name} recorded={len(done.applied)}" + (f" to review again: {lowered}" if lowered else ""))
    return 0


def _remove(loader: TomlPackLoader, args: argparse.Namespace) -> int:
    try:
        ctx = load_kb_context(args.kb, sources="skip")
        fs, kb_dir = LocalFS(ROOT), Path(ctx.kb_dir)
        names = [p.name for p in ctx.pack.parts or (ctx.pack,)]
        if args.name not in names:
            raise ValueError(f"the KB has no pack {args.name!r}, it has {', '.join(names)}")
        if len(names) == 1:
            raise ValueError("a KB needs a pack, and this is its only one")
        at = names.index(args.name)
        places, written = list(ctx.pack_paths), list(fs.read_kb_config(str(kb_dir)).pack)
        del places[at], written[at]
        done = remove_pack(
            fs, ctx.codec, ctx.check_rows, kb_dir=str(kb_dir), dump_dir=str(ctx.dump_dir), now=ctx.pack, rest=open_packs(loader, places),
            name=args.name, renamed=lambda text: with_packs(text, written))
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL pack remove {exc}", file=sys.stderr)
        return 1
    if done.error or done.in_use:
        more = f" and {len(done.in_use) - 3} more" if len(done.in_use) > 3 else ""
        print(f"FAIL pack remove {done.error or 'nothing written, facts need this pack: ' + '; '.join(done.in_use[:3]) + more}", file=sys.stderr)
        return 1
    print(f"ok pack remove {args.name} (its words stay)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
