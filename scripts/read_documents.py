"""CLI: uv run scripts/read_documents.py [--next [--parts 4] | --document SOURCE:PATH ...] [--show] [--kb DIR]
     uv run scripts/read_documents.py --answers FILE [--reading ID] [--kb DIR]

What documents lay down (rules, duties, decisions) becomes items, read by a light model. Without an option it says
how many documents wait: those whose text, as it is now, no model has read. A document is read once, and again only
when its passages change; the wiki itself remembers it, for everybody who shares it.
`--next` writes the next ones into private files, one for each reader that can run no command (`kb-part-reader`), with all
that a reader needs. `--document` takes these, also when they were read. `--show` prints the parts in place of files.
`--answers` takes the lines that came back, all of them in one file. Each good line is recorded as `record.py` does it,
unconfirmed; a refused one is named with its number and stops no other. Then the documents count as read, also those
without any item, but not one of which every line was refused. No model is started here."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("read_documents", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.application.document_items_uc import remember_read, what_waits  # noqa: E402
from gungye_wiki.application.part_files_uc import remove_old_parts, remove_parts, write_parts  # noqa: E402
from gungye_wiki.domain.document_items import Answers, Document, Piece, documents_in, in_parts, known_items, part_text, take_answers  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.redaction import mask_output, mask_values  # noqa: E402
from gungye_wiki.domain.shell_words import in_powershell, quoted  # noqa: E402
from gungye_wiki.domain.told import one_line  # noqa: E402
from scripts import record  # noqa: E402
from scripts._wiring import KBContext, add_kb_option, closes_snapshots, load_kb_context  # noqa: E402


@closes_snapshots("read_documents")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Hand documents to a light model and record what they lay down.", epilog=(__doc__ or "").partition("\n\n")[2],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--next", action="store_true", help="Hand out the next documents that wait")
    parser.add_argument("--document", action="append", default=[], metavar="SOURCE:PATH", help="Hand out this document, also when it was read; may be given more than once")
    parser.add_argument("--parts", type=int, default=4, metavar="N", help="At most so many parts at once, one for each reader; a document that is longer comes whole (default 4)")
    parser.add_argument("--show", action="store_true", help="Print the parts in place of writing files")
    parser.add_argument("--answers", default="", metavar="FILE", help="The lines that the readers gave back")
    parser.add_argument("--reading", default="", metavar="ID", help="With --answers: the reading whose files may go")
    add_kb_option(parser)
    args = parser.parse_args(argv)
    if args.next + bool(args.document) + bool(args.answers) > 1:
        parser.error("give one of --next, --document and --answers")
    if args.show and not (args.next or args.document) or args.reading and not args.answers or args.parts < 1:
        parser.error("--show goes with --next or --document, --reading with --answers, and --parts is at least 1")
    try:
        ctx = load_kb_context(args.kb, sources="read" if args.answers else "skip")
        if args.answers:
            return _take(ctx, args.answers, args.reading)
        with ctx.codec.look(str(ctx.dump_dir)) as seen:
            rows = seen.everything()
        return _hand_out(ctx, rows, args) if args.next or args.document else _status(ctx, rows)
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"FAIL read_documents {mask_values(one_line(exc))}", file=sys.stderr)
        return 1


def _status(ctx: KBContext, rows: Rows) -> int:
    waits = what_waits(rows, ctx.pack)
    print(f"ok read_documents {waits.said or 'no document waits'}")
    _without_text(waits.no_text)
    return 0


def _without_text(documents: list[Document]) -> None:
    if documents:
        print(f"note read_documents {len(documents)} more cannot be read here, their text is not on this computer; update.py brings it when the source is there")


def _chosen(rows: Rows, ctx: KBContext, names: list[str]) -> list[Document]:
    there = {f"{d.source}:{d.path}": d for d in documents_in(rows, ctx.pack)}
    for name in names:
        if name not in there:
            raise ValueError(f"{name!r} is no document of this knowledge base; give it as <source>:<path>, after update.py has read it")
        if not there[name].readable:
            raise ValueError(f"the text of {name!r} is not on this computer; run update.py where its source is")
    return [there[name] for name in dict.fromkeys(names)]


def _hand_out(ctx: KBContext, rows: Rows, args: argparse.Namespace) -> int:
    waits = what_waits(rows, ctx.pack)
    chosen = _chosen(rows, ctx, args.document) if args.document else waits.documents
    _without_text(waits.no_text)
    parts: list[list[Piece]] = in_parts(chosen, args.parts)
    if not parts:
        print("ok read_documents no document waits")
        return 0
    taken = {piece.document.id: piece.document for part in parts for piece in part}
    known = known_items(rows, list(taken.values()))
    texts = [mask_output(part_text(ctx.pack, part, known, n)) for n, part in enumerate(parts, 1)]
    if args.show:
        print("\n\n".join(texts))
        return 0
    if ctx.cfg.cache == "null":
        raise ValueError('this knowledge base keeps nothing beside its dumps (cache = "null" in kb.toml), so there are no files: use --show')
    reading = hashlib.sha256("\n".join(piece.code for part in parts for piece in part).encode()).hexdigest()[:10]
    remove_old_parts(ctx.fs, ctx.clock, str(ctx.kb_dir))
    paths = write_parts(ctx.fs, ctx.clock, str(ctx.kb_dir), reading, texts)
    print(f"ok read_documents documents={len(taken)} parts={len(parts)} left after them={len(chosen) - len(taken)}")
    for path in paths:
        print(f"  {one_line(path)}")
    print(f"all lines that come back into one file, then{in_powershell(str(ctx.kb_dir))}: "
          f"uv run scripts/read_documents.py --answers <file> --reading {quoted(reading)} --kb {quoted(str(ctx.kb_dir))}")
    return 0


def _recorded(ctx: KBContext, answers: Answers) -> list[int]:
    """Records the lines, those that are refused left out; returns the numbers of the written ones."""
    left: list[record.Line] = []
    for number, line in answers.lines:
        try:
            left.append((number, *record._line(json.dumps(line, ensure_ascii=False))))
        except ValueError as exc:
            answers.refused[number] = mask_values(str(exc))
    while left:
        try:
            refused = record._written(ctx, left, write=True, form="").refused
        except ValueError:  # it does not say which line: each on its own then
            return [number for line in left for number in _recorded_alone(ctx, answers, line)]
        if not refused:
            break
        answers.refused |= refused
        left = [line for line in left if line[0] not in refused]
    return [line[0] for line in left]


def _recorded_alone(ctx: KBContext, answers: Answers, line: record.Line) -> list[int]:
    try:
        answers.refused |= record._written(ctx, [line], write=True, form="").refused
    except ValueError as exc:
        answers.refused[line[0]] = mask_values(str(exc))
    return [] if line[0] in answers.refused else [line[0]]


def _take(ctx: KBContext, file: str, reading: str) -> int:
    texts = [(n, text) for n, text in enumerate(Path(file).read_text(encoding="utf-8-sig").split("\n"), 1)
             if text.strip() and not text.strip().startswith("```")]
    if not texts:
        raise ValueError("the file of --answers has no line")
    with ctx.codec.look(str(ctx.dump_dir)) as seen:
        answers = take_answers(seen.everything(), ctx.pack, texts)
    written = _recorded(ctx, answers)
    tables = {number: line["table"] for number, line in answers.lines}
    read = answers.without_lost()
    remembered, problem = remember_read(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows, read) if read else (0, "")
    for number, why in sorted(answers.refused.items()):
        print(f"refused line {number}: {mask_values(one_line(why))}")
    for said in answers.unread:
        print(f"not read: {mask_values(one_line(said))}; it waits on")
    if problem:
        raise ValueError(f"the items are recorded, but not that the documents were read: {problem}")
    if reading and not answers.refused and not answers.unread:
        remove_parts(ctx.fs, str(ctx.kb_dir), reading)
    with ctx.codec.look(str(ctx.dump_dir)) as seen:
        waits = what_waits(seen.everything(), ctx.pack)
    items = sum(tables[number] == "node" for number in written)
    print(f"{'ok' if written or remembered else 'FAIL'} read_documents read={remembered} items={items} relations={len(written) - items} there already={answers.there}"
          f" nothing found={sum(d.id not in answers.cited.values() for d in read)} refused={len(answers.refused)} waiting={len(waits.documents)}"
          f"{'; run build.py, then review them' if written else ''}")
    return 0 if written or remembered else 1


if __name__ == "__main__":
    raise SystemExit(main())
