"""CLI: uv run scripts/clear_old_text.py --source NAME [--source-is-empty] [--backups-too] [--quotes-may-stay] [--apply] [--kb DIR]

Takes the text that an original does not hold any more out of what Gungye Wiki keeps on this computer, then reads every place again.
Without --apply it only shows what would go. No text is printed, only where it stood or stands. A fact that quotes the text is not
changed: it is named, and nothing is taken out before it is corrected, because only the old passage tells what to look for. Run it before
update.py: that takes the old passages out as well, and then no file can be searched for their words. --backups-too with --apply asks a
person at a terminal. Exit codes: 0 nothing was found, and the last line says whether files were searched, or a preview; 1 something is left,
a fault, or the person said no; 2 wrong use; 4 the source could not be read ("exit 4: source_not_read"), or only a person may go on; 5 a
source that gave text gives none now."""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from contextlib import closing
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("clear_old_text", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.ai_session import session_here  # noqa: E402
from gungye_wiki.adapters.cache._paths import default_cache_dir  # noqa: E402
from gungye_wiki.adapters.cache.left_text import day_and_size, files_of_wiki, files_with, older_copies, passages_in, remove_older_copies  # noqa: E402
from gungye_wiki.adapters.cache.passing_folder import folders_of_others  # noqa: E402
from gungye_wiki.adapters.cache.reading_cache import FolderReadings  # noqa: E402
from gungye_wiki.adapters.cache.view_cache import wiki_of_copy  # noqa: E402
from gungye_wiki.adapters.codec.on_disk import files_in  # noqa: E402
from gungye_wiki.adapters.lsp.pool import LocalServers  # noqa: E402
from gungye_wiki.adapters.state_lock import state_lock  # noqa: E402
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.application.documents_uc import draw_documents  # noqa: E402
from gungye_wiki.application.extract_uc import extract_sources  # noqa: E402
from gungye_wiki.application.ingest_uc import IngestOutcome, chunk_rows, ingest_sources  # noqa: E402
from gungye_wiki.application.sources import chosen_sources  # noqa: E402
from gungye_wiki.domain.model import TABLE_SPECS, Rows  # noqa: E402
from gungye_wiki.domain.not_seen import FOLDER_CLOSED  # noqa: E402
from gungye_wiki.domain.old_text import IN_ALL, Words, words_of  # noqa: E402
from gungye_wiki.domain.passages import document_of  # noqa: E402
from gungye_wiki.domain.row_hash import row_key_for_row  # noqa: E402
from gungye_wiki.domain.shell_words import in_powershell, quoted  # noqa: E402
from gungye_wiki.domain.table_files import table_of  # noqa: E402
from gungye_wiki.domain.told import one_line  # noqa: E402
from scripts._copies import clear_copies  # noqa: E402
from scripts._terminal import answered, somebody_sees, somebody_there  # noqa: E402
from scripts._wiring import (  # noqa: E402
    GIVES_NONE_NOW,
    SOURCE_NOT_READ,
    KBContext,
    add_kb_option,
    closes_snapshots,
    exit_4,
    load_kb_context,
    make_code_analyzers,
    make_evidence_adapters,
    make_vcs_by_kind,
    with_texts_to_build,
)

NOT_COVERED = (
    "Not covered: the history of git and what a running command has unpacked from it, every clone and other computer, the folders of other wikis, copies made by hand, and images of designs "
    "(uv run scripts/cache.py purge), and text that update.py or ingest.py took out before. A password that stood there must be changed."
)
_ONLY_A_PERSON = 4
_NO_TEXT = ("parsers-*", "pycache")  # in the cache folder: programs that were fetched


@dataclass
class Gone:
    """What the source does not hold any more."""

    outcome: IngestOutcome
    passages: list[dict[str, Any]] = field(default_factory=list)
    held: list[dict[str, Any]] = field(default_factory=list)  # as well, but somebody reviewed what they are linked to
    links: list[str] = field(default_factory=list)  # the reviewed links that hold them
    words: Words = Words()
    after: Rows = field(default_factory=Rows)  # what the wiki holds once the passages are out and the documents are drawn from the others


def _rows(ctx: KBContext) -> Rows:
    with ctx.codec.look(str(ctx.dump_dir)) as look:
        return look.everything()


def _look(ctx: KBContext, name: str, empty: bool) -> Gone:
    """Reads the source and compares; nothing is written."""
    rows, vcs = _rows(ctx), make_vcs_by_kind(ctx.kb_dir)
    with closing(LocalServers()) as servers:
        made, outcome = chunk_rows(
            ctx.fs, ctx.pack, vcs, make_evidence_adapters(ctx.kb_dir, servers=servers), rows,
            kb_dir=str(ctx.kb_dir), source_filter=name, go_on=empty, as_empty=[name] if empty else ())
    if not outcome.ok:
        return Gone(outcome)
    held_ids = set(outcome.held)
    today = {str(c["chunk_id"]): c["text"] for c in made.table("chunk") if c["chunk_id"] not in held_ids}
    texts = {text for text in today.values() if text}
    stored = [c for c in rows.table("chunk") if c["source"] == name]
    # A text that only stands in another place now is not gone. One that this computer does not have is known by its id alone.
    if any(not c["text"] for c in stored):  # the rows of an older format hold no text; the search database that was built from them does
        built = passages_in(ctx.kb_dir / "kb.db", name) or {}
        stored = [{**c, "text": c["text"] or built.get(str(c["chunk_id"]), "")} for c in stored]
    passages = [c for c in stored if c["chunk_id"] not in held_ids and c["text"] not in texts and (c["text"] or c["chunk_id"] not in today)]
    return Gone(
        outcome, passages, [c for c in stored if c["chunk_id"] in held_ids],
        [row_key_for_row("chunk_node", link) for link in rows.table("chunk_node") if link["chunk_id"] in held_ids],
        words_of((str(c["text"] or "") for c in passages), texts),
        draw_documents(ctx.fs, ctx.pack, vcs["doc"] if "doc" in vcs else vcs["none"], made.copy(), kb_dir=str(ctx.kb_dir))[0])


def _stops(ctx: KBContext, name: str, empty: bool, gone: Gone, again: str) -> int:
    """The exit code when the source was not read whole, 0 when it was. Then nobody can say what it holds, and nothing is changed."""
    found = gone.outcome
    if not found.ok:
        print(f"FAIL clear_old_text {'; '.join(found.errors)}; nothing was changed", file=sys.stderr)
        return 1
    if name in found.away:
        why = ctx.unseen().get(name, FOLDER_CLOSED)
        print(f"FAIL clear_old_text source {name!r} was not read: {why}. Its {found.away[name]} piece(s) stay and nothing was changed.", file=sys.stderr)
        if why != FOLDER_CLOSED:
            print(f"If its files were deleted for good, say so{in_powershell(name, str(ctx.kb_dir))}: {again} --source-is-empty", file=sys.stderr)
        return exit_4(SOURCE_NOT_READ)
    if name in found.lost and not empty:
        print(f"FAIL clear_old_text source {name!r} gave {found.lost[name]} piece(s) before and gives none now. They stay and nothing was changed.", file=sys.stderr)
        print(f"If its text was deleted for good, say so{in_powershell(name, str(ctx.kb_dir))}: {again} --source-is-empty", file=sys.stderr)
        return GIVES_NONE_NOW
    parts = [one_line(place) for _, place in found.unread] + [one_line(document) for _, document, _, _ in found.personal]
    if parts or found.refused:
        print(f"FAIL clear_old_text {len(parts) + len(found.refused)} part(s) of source {name!r} were not taken in, so what they hold cannot be compared: "
              f"{', '.join(parts[:5]) or 'see ingest.py'}. Nothing was changed.", file=sys.stderr)
        return 1
    return 0


def _quotes(ctx: KBContext, rows: Rows, words: Words) -> tuple[list[str], set[str]]:
    """What holds a piece of the old text although this command is done: (its places, the pieces that stand there). `rows`: as they are then."""
    places, quoted_pieces = list[str](), set[str]()
    for table in TABLE_SPECS:
        for row in rows.table(table) if table != "chunk" else ():
            said = "\n".join(value for value in row.values() if isinstance(value, str))
            if here := {piece for piece in words.pieces if piece in said}:
                quoted_pieces |= here
                key = row_key_for_row(table, row)
                drawn = " (drawn by extract.py or map.py)" if row.get("origin") == "extract" else ""
                places.append(f"a row of {table} whose own id holds it" if any(piece in key for piece in here) else one_line(key) + drawn)
    deletions = [path for name, path in files_in(ctx.dump_dir).items() if table_of(name).startswith("deleted_row")]  # every file of a deletion
    kept = [*deletions, ctx.kb_dir / "snapshots", ctx.kb_dir / "questions.jsonl"]
    for piece in words.pieces:
        if found := files_with([piece], [path for path in kept if path.exists()])[0]:
            quoted_pieces.add(piece)
            places += map(str, found)
    return list(dict.fromkeys(places)), quoted_pieces


def _tell_quotes(places: list[str], may_stay: bool) -> None:
    print(f"{len(places)} place(s) of this wiki hold words of the old text, and this command does not change them"
          f"{'; they stay, as you said' if may_stay else ''}:")
    for place in places[:20]:
        print(f"  {place}")
    if len(places) > 20:
        print(f"  and {len(places) - 20} more")


def _show(gone: Gone, copies: list[Path], backups_too: bool, applied: bool) -> None:
    if not gone.passages:
        print("no old passage is known: update.py or ingest.py took it out before, or nothing was deleted. Files are NOT searched then, because the old "
              "words are not known any more. For a proof this command has to run before update.py")
    print(f"{'taken out' if applied else 'would take out'}: {len(gone.passages)} passage(s) that the source does not hold any more")
    for document, count in sorted(Counter(document_of(str(c["locator_json"])) for c in gone.passages).items()):
        print(f"  {one_line(document)}: {count}")
    if gone.words.unsaid and not applied:
        print(f"  files will NOT be searched for {gone.words.unsaid} of them: too short, not on this computer, or their words stand in the source as well")
    print(f"{'cleared' if applied else 'would clear'}: the search database (built anew), the kept answers, excerpts and readings of the code, "
          "those of version 0.8.3 too, left temporary folders")
    if copies:
        print(f"{len(copies)} backup(s) and recovery copies of an earlier state, which may hold the text:")
    for path in copies:
        what = "stays without --backups-too" if not backups_too else "deleted" if applied else f"would delete ({day_and_size(path)})"
        print(f"  {what}: {path}")


def _may_delete(gone: Gone, copies: list[Path], name: str, kb: str, again: str) -> int:
    """0 after the yes of a person. The copies are the only way back of a migration or a repair, and nothing brings them back."""
    _show(gone, copies, backups_too=True, applied=False)
    if session_here() or not (somebody_there() and somebody_sees()):
        print("FAIL clear_old_text nothing was changed: only a person at a terminal may delete backups, and a terminal that an AI tool started does not count. "
              f"Ask the user to run this themselves in a terminal window{in_powershell(name, kb)}: {again} --backups-too --apply", file=sys.stderr)
        print("Without --backups-too the rest can be done now, and the backups stay.", file=sys.stderr)
        return _ONLY_A_PERSON
    try:
        said = answered(
            f"\n위에 적힌 백업 {len(copies)}개를 지울까요? 지우면 되살릴 수 없고, 저장 형식을 바꾸거나 복구하기 전으로 돌아갈 수 없습니다.\n"
            f"Delete the {len(copies)} backup(s) named above for good? They are the only way back to the state before a migration or a repair. [y/N] ")
    except KeyboardInterrupt:
        said = ""
    if said.lower() in ("y", "yes"):
        return 0
    print("\nFAIL clear_old_text nothing was changed, because you did not say yes. Without --backups-too the backups stay and the rest is done.", file=sys.stderr)
    return 1


def _clear(ctx: KBContext, name: str, empty: bool, agreed: list[Path]) -> str:
    """What went wrong, "" when every step was done."""
    with closing(LocalServers()) as servers:
        done = ingest_sources(
            ctx.fs, ctx.codec, ctx.pack, make_vcs_by_kind(ctx.kb_dir), make_evidence_adapters(ctx.kb_dir, servers=servers),
            kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), source_filter=name, go_on=empty, as_empty=[name] if empty else ())
    if not done.ok:
        return "; ".join(done.errors)
    drawn = extract_sources(
        ctx.fs, ctx.codec, ctx.clock, ctx.pack, make_vcs_by_kind(ctx.kb_dir), make_evidence_adapters(ctx.kb_dir),
        analyzers=make_code_analyzers(ctx.pack), kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), source_filter=name)
    if not drawn.ok and not drawn.nothing_matched:
        return f"the passages were taken out, but the rows of the documents were not drawn again: {'; '.join(drawn.errors)}"
    ctx = with_texts_to_build(ctx)
    built = build_kb(ctx.codec, ctx.store, ctx.clock, str(ctx.dump_dir), ctx.pack, personal=ctx.cfg.personal)
    if not built.ok:
        return f"the passages were taken out, but the search database was not built: {'; '.join(built.errors or [])}"
    if agreed:
        with state_lock(ctx.kb_dir):
            if stays := remove_older_copies(ctx.kb_dir, agreed):
                return f"could not be deleted: {', '.join(map(str, stays))}"
    left = clear_copies(ctx, always=True, former=True)[1]
    if not FolderReadings(default_cache_dir() / "readings", ctx.kb_dir).forget():
        left.append("the kept readings of the code")
    return f"could not be cleared: {' and '.join(left)}" if left else ""


def _left(ctx: KBContext, name: str, empty: bool, words: Words) -> tuple[list[str], int]:
    """Reads every place again: (what is left and where, how many files were searched)."""
    kb, cache = ctx.kb_dir, default_cache_dir()
    now = _look(ctx, name, empty)
    left = [] if now.outcome.ok else [f"the source could not be read again: {'; '.join(now.outcome.errors)}"]
    if now.passages:
        left.append(f"{len(now.passages)} passage(s) in the rows of this wiki")
    for passage in now.held:
        left.append(f"a passage of {one_line(document_of(str(passage['locator_json'])))}, which stays because a link to it was reviewed")
    for link in now.links:
        left.append(f"  delete that link first{in_powershell(link, str(kb))}: uv run scripts/delete.py {quoted(link)} --reason 'text removed' --kb {quoted(str(kb))}")
    stored = {str(c["chunk_id"]): str(c["text"] or "") for c in _rows(ctx).table("chunk") if c["source"] == name}
    if passages_in(kb / "kb.db", name) != stored:
        left.append(f"{kb / 'kb.db'} does not hold the same passages as the rows")
    left += [f"{path} is a copy of an earlier state; --backups-too deletes it after the yes of a person" for path in older_copies(kb)]

    places = [path for path in cache.iterdir() if not any(path.match(one) for one in _NO_TEXT)] if cache.is_dir() else []
    found, closed, read = files_with(words.pieces, [*files_of_wiki(kb), *places, *folders_of_others()])
    older = older_copies(kb)
    for path in found:
        if any(path == copy or copy in path.parents for copy in older):
            continue  # named above
        wiki = wiki_of_copy(cache, path)
        whose = f", kept for the wiki {wiki}: run this command there if it reads the same source" if wiki and wiki != kb else ""
        left.append(f"{path}{whose}")
    left += [f"{path} could not be read" for path in closed]
    return left, read


def _tell_proof(gone: Gone, left: list[str], read: int, words: Words) -> int:
    """`words`: those that were looked for. Without any, no file was searched, and the last line says so."""
    may_stay = len(gone.words.pieces) - len(words.pieces)
    if words.pieces:
        print(f"looked again: the rows, the search database, and {read} file(s) for {len(words.pieces)} piece(s) of the old text")
    else:
        print("looked again: the rows and the search database; no file was searched")
    if words.unsaid:
        print(f"note: files were not searched for {words.unsaid} passage(s): too short, not on this computer, or their words stand in the source as well")
    if may_stay:
        print(f"note: files were not searched for {may_stay} piece(s) that you let stay in this wiki")
    if words.beyond:
        print(f"note: files were searched for {IN_ALL} pieces at most; {words.beyond} more passage(s) were compared in the rows and the database alone")
    for line in left:
        print(f"LEFT {line}")
    print(NOT_COVERED)
    if left:
        print("FAIL clear_old_text something is left on this computer; the places stand above", file=sys.stderr)
        return 1
    if words.pieces:
        whole = "" if not (words.unsaid or words.beyond or may_stay) else "; files were not searched for all of it, see the notes above"
        print(f"ok clear_old_text nothing is left of the {len(gone.passages)} passage(s) taken out now, in the places above{whole}")
        return 0
    why = "the old words are not known any more" if not gone.passages else "all words of the old text may stay or cannot be searched for, see the notes above"
    print(f"ok clear_old_text: the rows and the search database hold no old passage; the kept copies were cleared, files were NOT searched, because {why}")
    return 0


@closes_snapshots("clear_old_text")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Take text that a source does not hold any more out of what Gungye Wiki keeps on this computer, and look again whether any is left.")
    parser.add_argument("--source", required=True, metavar="NAME", help="The source, by its name in this wiki")
    parser.add_argument("--source-is-empty", action="store_true",
                        help="Its files were deleted for good: take a folder that is gone or gives no text as empty. Without this nothing is taken out then")
    parser.add_argument("--backups-too", action="store_true", help="Delete the backups of migrations and the recovery copies of the database as well; with --apply a person is asked")
    parser.add_argument("--quotes-may-stay", action="store_true",
                        help="Facts and other files of this wiki that hold words of the old text were looked at and may keep them")
    parser.add_argument("--apply", action="store_true", help="Do it; without this it is only shown")
    add_kb_option(parser)
    args = parser.parse_args(argv)
    name, empty = args.source, args.source_is_empty
    try:
        ctx = load_kb_context(args.kb)
        if not chosen_sources(_rows(ctx), name):
            print(f"FAIL clear_old_text this wiki has no source named {name!r}", file=sys.stderr)
            return 2
        again = f"uv run scripts/clear_old_text.py --source {quoted(name)} --kb {quoted(str(ctx.kb_dir))}"
        gone = _look(ctx, name, empty)
        if code := _stops(ctx, name, empty, gone, again):
            return code
        copies = older_copies(ctx.kb_dir)
        places, pieces = _quotes(ctx, gone.after, gone.words)
        if places:
            _tell_quotes(places, args.quotes_may_stay)
            if args.apply and not args.quotes_may_stay:
                print("FAIL clear_old_text nothing was changed: correct those first, or delete them (delete.py) and take the text of the deletion out as "
                      "well (delete.py --purge), or add --quotes-may-stay. Do not run update.py before that. Once the passages are taken out nobody can look for their words any more", file=sys.stderr)
                return 1
        if not args.apply:
            _show(gone, copies, args.backups_too, applied=False)
            print(NOT_COVERED)
            print("ok clear_old_text preview: nothing was changed; the same command with --apply does it. Run update.py after that, not before")
            return 0
        agreed = copies if args.backups_too else []
        if agreed:
            same = again + " --source-is-empty" * empty + " --quotes-may-stay" * args.quotes_may_stay
            if code := _may_delete(gone, agreed, name, str(ctx.kb_dir), same):
                return code
        if fault := _clear(ctx, name, empty, agreed):
            print(f"FAIL clear_old_text {fault}", file=sys.stderr)
            return 1
        _show(gone, copies, args.backups_too, applied=True)
        words = replace(gone.words, pieces=tuple(piece for piece in gone.words.pieces if piece not in pieces))
        left, read = _left(ctx, name, empty, words)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"FAIL clear_old_text {exc}", file=sys.stderr)
        return 1
    return _tell_proof(gone, left, read, words)


if __name__ == "__main__":
    raise SystemExit(main())
