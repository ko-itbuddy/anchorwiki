"""CLI: uv run [--extra map] scripts/migrate.py [--kb DIR] [--format [--without-text-of SOURCE] | --merge-lines | --merge [--take ROW=ours|theirs] [--apply] | --ids [--apply] [--resolve ...]]

`--format` writes a KB of an older format in the newest one, whose files hold no text of passages; it makes a backup first, reads every
text again from its original and compares every row before it exchanges. A text that does not come back stops it, unless `--without-text-of`
names its source: that text stays on this computer alone.
`--merge-lines` only fills in the lines of `dumps/.gitattributes` without which git stops at these files in every merge.
`--merge` finishes a merge that git has stopped: it joins the rows of both branches by their names, shows what both changed differently until
`--take` says which side holds, and writes with `--apply`.
`--ids` carries rows along when the ids of code nodes change, as after a file has moved.
`--extra map` brings the parsers that find the new ids of hand-written rows about Java, PHP and
TypeScript code; without it those rows are held and the output says so.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("migrate", packages=True)  # before an import that such a Python cannot do

from kagkit.domain.redaction import mask_values  # noqa: E402
from kagkit.domain.personal_data import find_personal  # noqa: E402
from kagkit.adapters.codec.old_dumps import OldWiki  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.row_ids import RowIds  # noqa: E402
from kagkit.adapters.vcs.state_folder import tracked_store  # noqa: E402
from kagkit.application.gateway import keep_out_of_git  # noqa: E402
from kagkit.application.migrate_uc import apply_pending_migrations, migrate_ids  # noqa: E402
from kagkit.application.move_format_uc import fill_in_merge_lines, move_format  # noqa: E402
from kagkit.application.move_rest_uc import ANSWERS, NEED_LOOK, LinesLeft  # noqa: E402
from kagkit.application.move_texts_uc import HISTORY, TextsLeft  # noqa: E402
from kagkit.domain.pack_lines import lines_to_take_over  # noqa: E402
from kagkit.domain.shell_words import in_powershell, quoted  # noqa: E402
from kagkit.domain.told import one_line  # noqa: E402
from scripts._merge import merge, refuse_settings_in_conflict  # noqa: E402
from scripts._move_texts import OriginalsHere  # noqa: E402
from scripts._wiring import (  # noqa: E402
    KBContext,
    add_kb_option,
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


def _may_stand(ctx, rows, texts: list[str]) -> list[bool]:  # noqa: ANN001
    """For each text of a line that is left out, whether a committed file may hold its words. When in doubt it may not."""
    if ctx.peers is None or ctx.peers.blind():
        return [False] * len(texts)
    names = [peer.name for peer in ctx.peers.known.peers]
    named = re.compile("|".join([r"ext\.kb\.|\bkb\.[a-z0-9-]+/", *(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])" for name in names)]), re.I)
    told = ctx.peers.telling(rows, {("left", (str(at),)): [text] for at, text in enumerate(texts)})
    return [
        mask_values(text) == text and not find_personal(text, ctx.cfg.personal.patterns) and not named.search(text)
        and ("left", (str(at),)) not in told
        for at, text in enumerate(texts)
    ]


def _move_format(kb: str, answers_file: str | None = None, without: Sequence[str] = ()) -> int:
    folder = str(Path(kb).resolve())

    def command(answers: str | None, names: Sequence[str]) -> str:
        parts = [f"{in_powershell(folder, *names, *([answers] if answers else []))}: uv run scripts/migrate.py --format"]
        parts += [f"--without-text-of {quoted(name)}" for name in names]
        parts += [f"--answers {quoted(answers)}"] if answers else []
        return " ".join([*parts, f"--kb {quoted(folder)}"])

    try:
        ctx = load_kb_context(kb, sources="skip", moving=True)
        wiki = OldWiki(ctx.kb_dir, ctx.codec)
        lacking = lines_to_take_over(ctx.pack, TomlPackLoader().load(str(ROOT / "packs" / "code-repo")))
        said = move_format(wiki, RowIds(ctx.clock), ctx.fs, ctx.clock, OriginalsHere(ctx), without_text_of=without, kb_dir=str(ctx.kb_dir), stored_as=ctx.cfg.codec,
                           answers=json.loads(Path(answers_file).read_text(encoding="utf-8-sig")) if answers_file else None,
                           may_stand=lambda rows, texts: _may_stand(ctx, rows, texts))
        for line in (*said[:-1], *lacking, said[-1]):
            print(one_line(line))
    except LinesLeft as left:
        print("FAIL migrate format: nothing was changed. These lines cannot be moved as they stand:", file=sys.stderr)
        for line in left.said:
            print(one_line(line), file=sys.stderr)
        answers = str(Path(str(left.path)).with_name(ANSWERS))
        print(f"Answer each number of the list below in {one_line(answers)}, then run this{command(answers, without)}", file=sys.stderr)
        print(one_line(str(left)), file=sys.stderr)
        return NEED_LOOK
    except TextsLeft as left:
        print("FAIL migrate format: nothing was changed. The new files hold no text of passages, and these did not come back from their "
              "originals as they are here:", file=sys.stderr)
        for line in left.said:
            print(one_line(line), file=sys.stderr)
        if left.said:
            print(f"Put the originals back where the sources say, then run this{command(answers_file, without)}", file=sys.stderr)
        if left.closed:
            print("AnchorWiki never opens a file whose name looks like keys or passwords, also when it is an ordinary document. These originals "
                  "may stand where they were:", file=sys.stderr)
            for line in left.closed:
                print(one_line(line), file=sys.stderr)
            print("Move without their texts first, as said below. Then give each of these files, or the folder that is named beside it, another "
                  "name in its repository, commit and push it, and run update.py: the text is read under the new name", file=sys.stderr)
        print(f"{'Or let' if left.said else 'Let'} these texts leave the files: they stay in the database and the backup of this computer, and other "
              f"computers will not have them. For that run this{command(answers_file, [*without, *left.sources])}", file=sys.stderr)
        print(HISTORY, file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL migrate format: {exc}".replace("<dir>", quoted(folder)), file=sys.stderr)
        print(f"then run this{command(answers_file, without)}", file=sys.stderr)
        return 1
    return 0


def _tidy(ctx: KBContext) -> None:
    """What only this machine needs stays out of git from now on."""
    if keep_out_of_git(ctx.fs, str(ctx.kb_dir)):
        print("note .gitignore now names .state/, kb.db and kb.db-*: commit it too")
    if command := tracked_store(ctx.kb_dir):
        print(f"note git still tracks the search database, which every machine makes for itself. This leaves it on the disk: {command}")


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
        ctx.check_rows,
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
            print(one_line(f"FAIL migrate --ids {err}"), file=sys.stderr)
        return res.exit_code
    for key, reason in sorted(res.held.items()):
        print(one_line(f"held: {key} ({reason})"))
    if res.held:
        print("to choose, add --resolve '<row>=<new id>'; the relations of a function follow the choice made for it")
    for label, items in (("lowered", res.lowered), ("deleted", res.deleted), ("replaced", res.replaced)):
        for item in items:
            print(one_line(f"{label}: {item}"))
    for old, new in sorted(res.moved.items()):
        print(one_line(f"moved: {old} -> {new}"))
    for key in res.still_deleted:
        print(f"still deleted at its new place: {key}")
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
    parser = argparse.ArgumentParser(description="Apply pending pack migrations, move the format, or re-key code node ids.")
    add_kb_option(parser)
    parser.add_argument("--format", action="store_true", help="Write a KB of an older format in the newest one (makes a backup first)")
    parser.add_argument("--answers", metavar="FILE", help="With --format: the answers for the lines that an earlier run left")
    parser.add_argument("--without-text-of", action="append", default=[], metavar="SOURCE",
                        help="With --format: move although texts of this source do not come back; only this computer keeps them")
    parser.add_argument("--merge-lines", action="store_true",
                        help="Only fill in the missing lines of dumps/.gitattributes; the format of the KB stays")
    parser.add_argument("--ids", action="store_true", help="Move code node ids, as after a file has moved (preview by default)")
    parser.add_argument("--merge", action="store_true", help="Finish a merge that git has stopped, row by row (preview by default)")
    parser.add_argument("--take", action="append", default=[], metavar="ROW_KEY=ours|theirs", help="With --merge: which side holds for an open row")
    parser.add_argument("--apply", action="store_true", help="With --ids and --merge: write the result")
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
    if args.format:
        return _move_format(args.kb, args.answers, list(dict.fromkeys(args.without_text_of)))

    try:
        if args.merge:
            refuse_settings_in_conflict(args.kb)
            return merge(load_kb_context(args.kb, sources="skip"), args.take, args.apply)
        ctx = load_kb_context(args.kb, sources="read" if args.ids else "skip")
        if args.merge_lines:
            filled = fill_in_merge_lines(ctx.fs, str(ctx.kb_dir), ctx.cfg.codec)
            print("ok migrate --merge-lines filled in dumps/.gitattributes: commit it" if filled else "ok migrate --merge-lines nothing to do")
            return 0
        if args.apply:
            _tidy(ctx)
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
            print(one_line(f"FAIL migrate {err}"), file=sys.stderr)
        return 1
    print(f"ok migrate applied={len(res.applied)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
