"""CLI: uv run scripts/words.py --row ID --add "word; two words" | --file words.json | --missing | --review | --judge FILE [--kb DIR]

Everyday words of single rows: a search finds the row by them, an answer never cites them.
`--file` takes {"<node id>": ["word", ...]}; `--missing` lists the rows without words as JSON.
Until a word is reviewed, a row that only it leads to is marked. `--review` prints the next row with
unreviewed words for an independent reviewer: is this what people call THIS thing, and does it not
fit one of the rows beside it better? `--judge` takes the verdicts, one for each word:
[{"row_key": ..., "row_sha256": ..., "verdict": "pass|refuted|unresolved", "reason": ...}].
A word that passes is confirmed, a refuted one leads nowhere.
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

stop_if_too_old("words")  # before an import that such a Python cannot do

from kagkit.application.words_uc import add_words, count_without_words, judge_words, next_words_review, without_words  # noqa: E402
from kagkit.domain.redaction import mask_tree  # noqa: E402
from scripts._wiring import add_kb_option, closes_snapshots, load_kb_context  # noqa: E402


@closes_snapshots("words")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Add everyday words to rows, for search only.")
    parser.add_argument("--row", default="", metavar="ID", help="Node id that gets the words of --add")
    parser.add_argument("--add", default="", help="Words or short phrases, separated by ';'")
    parser.add_argument("--file", default="", help='JSON file: {"<node id>": ["word", ...]}')
    parser.add_argument("--missing", action="store_true", help="List the rows that have no words yet, as JSON")
    parser.add_argument("--count", action="store_true", help="With --missing: only how many rows, by type")
    parser.add_argument("--reason", default="", help="Why a word may also be a term or a word of another row")
    parser.add_argument("--review", action="store_true", help="Print a row (the one of --row) with its unreviewed words, as JSON")
    parser.add_argument("--judge", default="", metavar="FILE", help="JSON list of verdicts of an independent reviewer")
    add_kb_option(parser)
    args = parser.parse_args(argv)
    if bool(args.add) + bool(args.file) + args.missing + args.review + bool(args.judge) != 1 or bool(args.row) != (bool(args.add) or args.review and bool(args.row)):
        print("FAIL words give --row with --add, or --file, --missing, --review, or --judge", file=sys.stderr)
        return 2
    if args.count and not args.missing:
        print("FAIL words --count goes with --missing", file=sys.stderr)
        return 2
    try:
        ctx = load_kb_context(args.kb, sources="skip")
        if args.count:
            print(json.dumps(count_without_words(ctx.codec.read(str(ctx.dump_dir)), ctx.pack), ensure_ascii=False))
            return 0
        if args.missing:
            print(json.dumps(without_words(ctx.codec.read(str(ctx.dump_dir)), ctx.pack), ensure_ascii=False, indent=1))
            return 0
        if args.review:
            item = next_words_review(ctx.codec.read(str(ctx.dump_dir)), ctx.pack, args.row)
            print(json.dumps(mask_tree(asdict(item)), ensure_ascii=False, indent=1) if item else "ok words review none")
            return 0
        if args.judge:
            errors = judge_words(ctx.codec, ctx.clock, str(ctx.dump_dir), ctx.pack, json.loads(Path(args.judge).read_text(encoding="utf-8")))
            for error in errors:
                print(f"FAIL words {error}", file=sys.stderr)
            if not errors:
                print("ok words judged; run build.py")
            return 1 if errors else 0
        given = json.loads(Path(args.file).read_text(encoding="utf-8")) if args.file else {args.row: args.add.split(";")}
        if not isinstance(given, dict) or not all(isinstance(v, list) and all(isinstance(w, str) for w in v) for v in given.values()):
            raise ValueError("--file must hold an object of lists of words")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL words {exc}", file=sys.stderr)
        return 1
    done = add_words(ctx.codec, str(ctx.dump_dir), ctx.pack, given, reason=args.reason)
    for error in done.errors:
        print(f"FAIL words {error}", file=sys.stderr)
    if done.ok:
        print(f"ok words rows={done.rows} new={done.words}; run build.py, then review them")
    return 0 if done.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
