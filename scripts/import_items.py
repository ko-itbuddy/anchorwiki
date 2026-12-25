"""CLI: uv run scripts/import_items.py FILE [--names FILE] [--all] [--apply] --kb DIR

Takes over the items and relations that another tool wrote down, from one JSON file; no model takes part.
Without --apply nothing is written: it says how many are new, how many are there already and which cannot be taken over, and why.
--apply writes exactly these, all in one change. The same file a second time adds nothing.

What the file holds, with a whole example: docs/guide/import-items.md."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("import_items", packages=True)  # before an import that such a Python cannot do

from kagkit.domain.redaction import mask_values  # noqa: E402
from kagkit.domain.shell_words import in_powershell, quoted  # noqa: E402
from kagkit.domain.told import one_line  # noqa: E402
from scripts._wiring import add_kb_option, closes_snapshots, load_kb_context, make_evidence_adapters, make_vcs_by_kind  # noqa: E402

if TYPE_CHECKING:
    from kagkit.application.import_items_uc import CodeNow, Left, Outcome
    from scripts._wiring import KBContext

SHOWN = 20  # so many reasons, unless --all asks for each


def _own_place(ctx: KBContext, code: CodeNow, path: Path, text: str) -> tuple[str, str] | str:
    """Source and path of the file itself, or why what rests on no line of code cannot cite it."""
    from kagkit.domain.imported import NotTaken, lines_of

    held, first = "", {copy: folder for folder, copy in ctx.fs.redirects.items()}  # a source is read from a copy of its last commit
    for name, source in code.sources.items():
        folder = Path(first.get(source.location, source.location)).resolve()
        if not path.is_relative_to(folder):
            continue
        inside = path.relative_to(folder).as_posix()
        try:
            if code.file(name, inside).lines == lines_of(text):
                return name, inside
        except NotTaken:
            pass
        held = name
    if held:
        return f"it names no line of code, so it cites its own place in {path.name}; commit that file as it is now, and push it where {held} has an origin"
    return (f"it names no line of code, so it cites its own place in {path.name}, which is in no registered folder; commit the file in a git folder, "
            f"then run{in_powershell(str(path.parent), str(ctx.kb_dir))}: uv run scripts/add_source.py <name> {quoted(str(path.parent))} --kind code --kb {quoted(str(ctx.kb_dir))}")


def _list(title: str, left: list[Left], every: bool) -> None:
    print(f"{title}: {len(left)}")
    for one in left if every else left[:SHOWN]:
        print(f"  line {one.line}: {mask_values(one_line(one.what))}: {mask_values(one_line(one.why))}")
    if len(left) > SHOWN and not every:
        print(f"  and {len(left) - SHOWN} more; --all names each")


def _tell(done: Outcome, every: bool, applied: bool) -> None:
    print("a trial: nothing was written" if not applied else "written" if done.new.total() else "nothing new: nothing was written")
    print(f"new: {done.new['node']} item(s), {done.new['edge']} relation(s); of these {done.confirmed} confirmed by the review that came along, "
          f"{done.listed_only} only in the imported list")
    print(f"there already: {done.there['node']} item(s), {done.there['edge']} relation(s)")
    _list("not taken over", done.not_taken, every)
    if done.unconfirmed:
        _list("unconfirmed, although a review came along", done.unconfirmed, every)


@closes_snapshots("import_items")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="import_items", description="Take over the items and relations that another tool wrote down.",
        epilog=(__doc__ or "").partition("\n\n")[2], formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", metavar="FILE", help="the JSON file with format, tool, items and relations")
    parser.add_argument("--names", default="", metavar="FILE", help="a TOML file with [kinds], [relations], [repositories] and [values]: their name = the name here")
    parser.add_argument("--all", action="store_true", help=f"name each that is not taken over, not only the first {SHOWN}")
    parser.add_argument("--apply", action="store_true", help="write what the trial counted")
    add_kb_option(parser)
    args = parser.parse_args(argv)

    from kagkit.adapters.store.foreign_items import read_import_file
    from kagkit.application.import_items_uc import CodeNow, import_items

    path = Path(args.file).resolve()
    try:
        given, text = read_import_file(path, Path(args.names) if args.names else None)
    except ValueError as exc:
        print(f"FAIL import_items {mask_values(str(exc))}", file=sys.stderr)
        return 2
    try:
        ctx = load_kb_context(args.kb, sources="read")
        kb_dir, dump_dir = str(ctx.kb_dir), str(ctx.dump_dir)
        with ctx.codec.look(dump_dir) as seen:
            code = CodeNow(ctx.fs, seen.everything(), ctx.pack, make_vcs_by_kind()["code"], make_evidence_adapters(ctx.kb_dir)["code"], kb_dir)
        done = import_items(
            ctx.codec, dump_dir, ctx.pack, ctx.check_rows, code, given, _own_place(ctx, code, path, text), write=args.apply)
    except Exception as exc:  # noqa: BLE001  a program that was started, or the wiki itself, says what is wrong
        print(f"FAIL import_items nothing was written; {mask_values(str(exc))}", file=sys.stderr)
        return 1
    _tell(done, args.all, args.apply)
    if not args.apply and done.new.total():
        names = f" --names {quoted(args.names)}" if args.names else ""
        print(f"to write these{in_powershell(args.file, args.names, kb_dir)}: uv run scripts/import_items.py {quoted(args.file)}{names} --apply --kb {quoted(kb_dir)}")
    elif args.apply and done.new.total():
        print(f"so that questions find them{in_powershell(kb_dir)}: uv run scripts/build.py --kb {quoted(kb_dir)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
