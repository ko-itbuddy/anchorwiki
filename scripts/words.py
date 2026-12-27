"""CLI: uv run scripts/words.py --row ID --add "word; two words" | --file words.json | --missing | --review | --judge FILE
     | --ask | --answers FILE | --decisions [--last 20] [--kb DIR]

Everyday words of single rows: a search finds the row by them, an answer never cites them.
`--file` takes {"<node id>": ["word", ...]}; `--missing` lists the rows without words as JSON.
Until a word is reviewed, a row that only it leads to is marked. `--review` prints the next row with
unreviewed words for an independent reviewer: is this what people call THIS thing, and does it not
fit one of the rows beside it better? `--judge` takes the verdicts, one for each word:
[{"row_key": ..., "row_sha256": ..., "verdict": "pass|refuted|unresolved", "reason": ...}].
A word that passes is confirmed, a refuted one leads nowhere.

Keywords, few of them for the whole wiki, each with many words: `--ask` prints the words of names that
lead to no keyword, with places; `--answers FILE` takes
{"choices": [{"word", "choice", "sure": true|false}], "new": [{"key", "words", "from", "reason"}]}.
`--decisions` shows who gave which word its place.
Before `--ask` prints, the program joins the words that are certain: the same word as one of a keyword, in
another form. What is left goes to Jev, a paid service of TypeSafe, only if you turn it on: write
`use = "jev"` into keyword-chooser.toml in your own settings folder (~/.config/anchorwiki), and set
TYPESAFE_API_KEY in the terminal. A knowledge base cannot turn it on. Then words of names and names of keywords
go to api.typesafe.ai: no code, path, id or text, no word that looks like a key or personal data, and
nothing at all from a knowledge base that does not say `visibility = "public"` unless you opt in with
`allow_private = true` or `allow_kbs = ["<name>"]` in `keyword-chooser.toml`.
`deny_kbs = ["<pattern>"]` always excludes matching names, paths, or sources.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("words", packages=True)  # before an import that such a Python cannot do

from kagkit.adapters.chooser.files import FileChooser  # noqa: E402
from kagkit.adapters.chooser.jev import WHAT_LEAVES, jev_of_this_user  # noqa: E402
from kagkit.adapters.peers import read_list  # noqa: E402
from kagkit.application.keywords_uc import ask_outside, decisions, join_sure, keywords_of, open_questions, take_in  # noqa: E402
from kagkit.application.words_uc import add_words, count_without_words, judge_words, next_words_review, without_words  # noqa: E402
from kagkit.domain.keyword_choice import Limits  # noqa: E402
from kagkit.domain.redaction import mask_tree  # noqa: E402
from kagkit.domain.told import one_line  # noqa: E402
from typing import Any

from scripts._linked import ask_waiting  # noqa: E402
from scripts._wiring import KBContext, add_kb_option, closes_snapshots, load_kb_context, named_row  # noqa: E402


@closes_snapshots("words")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Add everyday words to rows, for search only.", epilog=(__doc__ or "").partition("its place.\n")[2],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--row", action="append", default=[], metavar="ID", help="Node id that gets the words of --add; with --review it may be given more than once")
    parser.add_argument("--add", default="", help="Words or short phrases, separated by ';'")
    parser.add_argument("--file", default="", help='JSON file: {"<node id>": ["word", ...]}')
    parser.add_argument("--missing", action="store_true", help="List the rows that have no words yet, as JSON")
    parser.add_argument("--count", action="store_true", help="With --missing: only how many rows, by type")
    parser.add_argument("--reason", default="", help="Why a word may also be a term or a word of another row")
    parser.add_argument("--review", action="store_true", help="Print a row (the one of --row) with its unreviewed words, as JSON")
    parser.add_argument("--judge", default="", metavar="FILE", help="JSON list of verdicts of an independent reviewer")
    parser.add_argument("--ask", action="store_true", help="Print the words of names that lead to no keyword, and the keywords, as JSON")
    parser.add_argument("--answers", default="", metavar="FILE", help="Choices for the words of --ask, and new keywords, as JSON")
    parser.add_argument("--decisions", action="store_true", help="The latest words that got their place: keyword, by whom, when, verdict")
    parser.add_argument("--last", type=int, default=20, help="With --decisions: how many")
    add_kb_option(parser)
    args = parser.parse_args(argv)
    reviewed, args.row = args.row, args.row[-1] if args.row else ""
    if len(reviewed) > 1 and not args.review:
        parser.error("--row is given once, except with --review")
    asked = (args.add, args.file, args.missing, args.review, args.judge, args.ask, args.answers, args.decisions)
    if sum(map(bool, asked)) != 1 or bool(args.row) != (bool(args.add) or args.review and bool(args.row)):
        print("FAIL words give --row with --add, or --file, --missing, --review, --judge, --ask, --answers or --decisions", file=sys.stderr)
        return 2
    if args.count and not args.missing:
        print("FAIL words --count goes with --missing", file=sys.stderr)
        return 2
    try:
        ctx = load_kb_context(args.kb, sources="skip")
        if args.count:
            with ctx.codec.look(str(ctx.dump_dir)) as unit:
                print(json.dumps(count_without_words(unit.everything(), ctx.pack), ensure_ascii=False))
            return 0
        if args.missing:
            with ctx.codec.look(str(ctx.dump_dir)) as unit:
                print(json.dumps(without_words(unit.everything(), ctx.pack), ensure_ascii=False, indent=1))
            return 0
        if args.ask or args.answers or args.decisions:
            return _keywords(ctx, args)
        if args.review:
            return _review(ctx, reviewed or [""])
        if args.judge:
            errors = judge_words(ctx.codec, ctx.clock, str(ctx.dump_dir), ctx.pack, ctx.check_rows, json.loads(Path(args.judge).read_text(encoding="utf-8")))
            for error in errors:
                print(f"FAIL words {error}", file=sys.stderr)
            if not errors:
                print("ok words judged; run build.py")
                _ask_again(ctx)
            return 1 if errors else 0
        if args.row:
            if (row := named_row(ctx, args.row, ("words.py", argv))) is None:
                return 2
            args.row = row
        given = json.loads(Path(args.file).read_text(encoding="utf-8")) if args.file else {args.row: args.add.split(";")}
        if not isinstance(given, dict) or not all(isinstance(v, list) and all(isinstance(w, str) for w in v) for v in given.values()):
            raise ValueError("--file must hold an object of lists of words")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL words {exc}", file=sys.stderr)
        return 1
    done = add_words(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows, given, reason=args.reason)
    for error in done.errors:
        print(f"FAIL words {error}", file=sys.stderr)
    if done.ok:
        print(f"ok words rows={done.rows} new={done.words}; run build.py, then review them")
    return 0 if done.ok else 1


def _review(ctx: KBContext, asked: list[str]) -> int:
    """The row with words to judge, or for several rows a list of them; one review takes them all."""
    rows = [named_row(ctx, one) for one in asked]
    if None in rows:
        return 0
    with ctx.codec.look(str(ctx.dump_dir)) as unit:
        everything = unit.everything()
    items = [asdict(item) for row in rows if (item := next_words_review(everything, ctx.pack, row or ""))]
    if not items:
        print("ok words review none")
        return 0
    print(json.dumps(mask_tree(items if len(asked) > 1 else items[0]), ensure_ascii=False, indent=1))
    return 0


def _ask_again(ctx: KBContext) -> None:
    """The questions that waited for this review."""
    try:
        ask_waiting(ctx)
    except Exception as exc:  # noqa: BLE001  the verdicts are stored; what failed is the asking
        print(f"WARN words the questions that waited were not asked again ({type(exc).__name__}): {exc}", file=sys.stderr)


def _keywords(ctx: KBContext, args: argparse.Namespace) -> int:
    limits, dumps = Limits(), str(ctx.dump_dir)
    if args.decisions:
        print(json.dumps(mask_tree(decisions(ctx.codec, dumps, args.last)), ensure_ascii=False, indent=1))
        return 0
    if args.answers:
        return _take(ctx, FileChooser(Path(args.answers)), limits, args.answers)
    if not _settle(ctx, limits):
        return 1
    with ctx.codec.look(dumps) as unit:
        rows = unit.everything()
        keywords = keywords_of(rows, limits)
        asked = open_questions(rows, limits, FileChooser.most_options)[: FileChooser.most_questions]
    questions = []
    for q in asked:
        item = {"word": q.word, "rows": q.rows, "places": list(q.places)}
        if len(q.options) < len(keywords):  # else every keyword is an option
            item["options"] = list(q.options)
        questions.append(item)
    print(json.dumps(mask_tree({"keywords": keywords, "questions": questions}), ensure_ascii=False, indent=1))
    return 0


def _jev_scope(ctx: Any) -> tuple[tuple[str, ...], tuple[str, ...], str]:
    """KB names/IDs, folder/source tokens, and any source-read error (fail closed for Jev)."""
    cfg = getattr(ctx, "cfg", None)
    identity = getattr(cfg, "identity", None)
    names: list[str] = [val for val in (getattr(identity, "name", "") or "", getattr(identity, "id", "") or "") if val]
    places: list[str] = []
    kb_dir = getattr(ctx, "kb_dir", None)
    if kb_dir:
        resolved = Path(kb_dir).resolve()
        places.append(str(resolved))
        places.extend(part for part in resolved.parts if part not in ("/", "\\"))
        try:
            for entry in read_list():
                if Path(entry.path).resolve() == resolved:
                    names.append(entry.name)
        except (OSError, ValueError):
            pass
    try:
        with ctx.codec.look(str(ctx.dump_dir)) as unit:
            sources = unit.everything().table("source")
    except (OSError, ValueError) as exc:
        return tuple(dict.fromkeys(names)), tuple(dict.fromkeys(p for p in places if p)), str(exc)
    for src in sources:
        places.append(str(src.get("name") or ""))
        loc = str(src.get("location") or "")
        if loc:
            places.append(loc)
            places.extend(part for part in loc.replace("\\", "/").split("/") if part)
    return tuple(dict.fromkeys(names)), tuple(dict.fromkeys(p for p in places if p)), ""


def _settle(ctx: KBContext, limits: Limits) -> bool:
    """The program, then Jev if this user turned it on. One line says how many words each took."""
    dumps = str(ctx.dump_dir)
    sure = join_sure(ctx.codec, dumps, ctx.pack, ctx.check_rows, limits=limits)
    if sure.error:
        print(one_line(f"FAIL words {sure.error}; nothing is changed"), file=sys.stderr)
        return False
    names, places, source_err = _jev_scope(ctx)
    if source_err:
        jev, why = None, f"Jev off: could not inspect sources ({source_err})"
    else:
        jev, why = jev_of_this_user(
            lambda: str(getattr(getattr(getattr(ctx, "cfg", None), "identity", None), "visibility", "")),
            names=names,
            places=places,
        )
    by_jev = 0
    if jev:
        print(f"note words {WHAT_LEAVES}", file=sys.stderr)
        done = ask_outside(ctx.codec, dumps, ctx.pack, ctx.check_rows, jev, ctx.cfg.personal, limits=limits)
        by_jev, why = done.joined, done.error or jev.problem
    if why:
        print(one_line(f"WARN words {why}"), file=sys.stderr)
    with ctx.codec.look(dumps) as unit:
        left = len(open_questions(unit.everything(), limits))
    more = "; run build.py" if sure.joined + by_jev else ""
    print(f"words: program {sure.joined}, Jev {by_jev if jev else 'off'}, left {left}{more}", file=sys.stderr)
    return True


def _take(ctx: KBContext, chooser: FileChooser, limits: Limits, file: str) -> int:
    if not chooser.readable:
        print(f"FAIL words {file} cannot be read as an object of choices; nothing is changed", file=sys.stderr)
        return 1
    done = take_in(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows, chooser, chooser.new, limits=limits)
    if done.error:
        print(one_line(f"FAIL words {done.error}; nothing is changed"), file=sys.stderr)
        return 1
    for why in done.refused:
        print(one_line(f"refused {why}"))
    for word, why in done.waits:
        print(one_line(f"waits {word}: {why}"))
    written = done.joined + done.nothing + len(done.made)
    if not written:
        print("ok words nothing written" if not done.refused else "FAIL words every answer was refused; nothing is changed")
        return 1 if done.refused else 0
    print(one_line(
        f"ok words joined={done.joined} nothing={done.nothing} new={len(done.made)} ({', '.join(done.made)}); run build.py"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
