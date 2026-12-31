"""CLI: uv run scripts/import_items.py FILE [--names FILE] [--all] [--apply [--with-reviews]] --kb DIR

Takes over the items and relations that another tool wrote down, from one JSON file; no model takes part.
Without --apply nothing is written: it says how many are new, how many are there already and which cannot be taken over, and why.
--apply writes exactly these, all in one change. The same file a second time adds nothing.
All of it is unconfirmed. --with-reviews takes the whole reviews of the file as well, after the yes of a person in a terminal.

What the file holds, with a whole example: docs/guide/import-items.md."""

from __future__ import annotations

import argparse
import sys
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("import_items", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.domain.redaction import mask_values  # noqa: E402
from gungye_wiki.domain.shell_words import in_powershell, quoted  # noqa: E402
from gungye_wiki.domain.told import one_line  # noqa: E402
from scripts._terminal import somebody_there  # noqa: E402
from scripts._wiring import add_kb_option, closes_snapshots, load_kb_context, make_evidence_adapters, make_vcs_by_kind  # noqa: E402

if TYPE_CHECKING:
    from gungye_wiki.application.import_items_uc import CodeNow, Left, Outcome
    from scripts._wiring import KBContext

ONLY_A_PERSON = 4  # as push_check.py says it
SHOWN = 20  # so many reasons, unless --all asks for each


def _own_place(ctx: KBContext, code: CodeNow, path: Path, text: str) -> tuple[str, str] | str:
    """Source and path of the file itself, or why what rests on no line of code cannot cite it."""
    from gungye_wiki.domain.imported import NotTaken, lines_of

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


def _named(left: list[Left], every: bool) -> list[str]:
    lines = [f"  line {one.line}: {mask_values(one_line(one.what))}: {mask_values(one_line(one.why))}" for one in (left if every else left[:SHOWN])]
    return lines if len(lines) == len(left) else [*lines, f"  and {len(left) - SHOWN} more; --all names each"]


def _list(title: str, left: list[Left], every: bool) -> None:
    print("\n".join([f"{title}: {len(left)}", *_named(left, every)]))


def _tell(done: Outcome, every: bool, applied: bool, taken: bool = False) -> None:
    print("a trial: nothing was written" if not applied else "written" if done.new.total() or done.confirmed else "nothing new")
    print(f"new: {done.new['node']} item(s), {done.new['edge']} relation(s); of these "
          f"{done.listed_only} only in the imported list")
    print(f"there already: {done.there['node']} item(s), {done.there['edge']} relation(s)")
    for note in done.evidence_warnings:
        print(f"note import_items {mask_values(note)}", file=sys.stderr)
    _list("not taken over", done.not_taken, every)
    if done.in_file:
        holding = "taken" if taken else "that hold and are not taken"
        print(f"reviews in the file: {done.in_file} = {done.reviewers.total()} {holding} + {len(done.unconfirmed)} that do not hold + {len(done.unused)} not used")
    if done.unconfirmed:
        _list("reviews that do not hold", done.unconfirmed, every)
    if done.unused:
        _list("reviews not used", done.unused, every)


def _reviewers(done: Outcome) -> str:
    """`3 by backend lead, 1 by qa`"""
    return ", ".join(f"{number} by {mask_values(one_line(name))}" for name, number in done.reviewers.most_common())


def _agreed(path: Path, done: Outcome, every: bool) -> bool:
    """The one yes of a person for all reviews of the file. They see each row that gets confirmed, and the lines it cites."""
    from scripts.push_check import agrees

    count, rows = done.reviewers.total(), "\n".join(_named(done.passed, every))
    return bool(agrees(
        f"{path}\n이 파일에 적힌 검토 {count}개를 그대로 받아 확인된 것으로 저장합니까? 다시 확인하지 않습니다.\n"
        f"Take the {count} review(s) of this file on its word, so that what passed is confirmed? Nobody checks it again.\n{_reviewers(done)}\n"
        f"확인된 것이 되는 행과 그 근거 줄 / rows that become confirmed, and the lines they cite: {len(done.passed)}\n{rows}\n"))


@closes_snapshots("import_items")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="import_items", description="Take over the items and relations that another tool wrote down.",
        epilog=(__doc__ or "").partition("\n\n")[2], formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", metavar="FILE", help="the JSON file with format, tool, items and relations")
    parser.add_argument("--names", default="", metavar="FILE", help="a TOML file with [kinds], [relations], [repositories] and [values]: their name = the name here")
    parser.add_argument("--all", action="store_true", help=f"name each that is not taken over, not only the first {SHOWN}")
    parser.add_argument("--apply", action="store_true", help="write what the trial counted")
    parser.add_argument("--with-reviews", action="store_true", help="with --apply: take the whole reviews of the file too; a person says yes to them in a terminal")
    add_kb_option(parser)
    args = parser.parse_args(argv)
    if args.with_reviews and not args.apply:
        parser.error("--with-reviews goes with --apply")
    if args.with_reviews and not somebody_there():
        print("FAIL import_items nothing was written; only a person can take the reviews of a file, in a terminal", file=sys.stderr)
        return ONLY_A_PERSON

    from gungye_wiki.adapters.store.foreign_items import read_import_file
    from gungye_wiki.application.import_items_uc import CodeNow, import_items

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
        store = partial(import_items, ctx.codec, dump_dir, ctx.pack, ctx.check_rows, code, given, _own_place(ctx, code, path, text))
        done = store(write=args.apply and not args.with_reviews)
        if args.with_reviews:
            if done.reviewers and not _agreed(path, done, args.all):
                print("FAIL import_items nothing was written: it was not agreed to", file=sys.stderr)
                return ONLY_A_PERSON
            done = store(write=True, with_reviews=True)
    except Exception as exc:  # noqa: BLE001  a program that was started, or the wiki itself, says what is wrong
        print(f"FAIL import_items nothing was written; {mask_values(str(exc))}", file=sys.stderr)
        return 1
    _tell(done, args.all, args.apply, args.with_reviews)
    names = f" --names {quoted(args.names)}" if args.names else ""
    if done.reviewers and not args.with_reviews:
        print(f"whole reviews in the file: {_reviewers(done)}; not taken, so nothing is confirmed. A person can take them in a terminal"
              f"{in_powershell(args.file, args.names, kb_dir)}: uv run scripts/import_items.py {quoted(args.file)}{names} --apply --with-reviews --kb {quoted(kb_dir)}")
    if args.with_reviews:
        print(f"reviews taken: {done.reviewers.total()}; confirmed: {done.confirmed}")
    if not args.apply and done.new.total():
        print(f"to write these{in_powershell(args.file, args.names, kb_dir)}: uv run scripts/import_items.py {quoted(args.file)}{names} --apply --kb {quoted(kb_dir)}")
    elif args.apply and done.new.total():
        print(f"so that questions find them{in_powershell(kb_dir)}: uv run scripts/build.py --kb {quoted(kb_dir)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
