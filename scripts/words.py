"""CLI: uv run scripts/words.py --row ID --add "word; two words" | --file words.json | --missing [--kb DIR]

Everyday words of single rows: a search finds the row by them, an answer never cites them.
`--file` takes {"<node id>": ["word", ...]}; `--missing` lists the rows without words as JSON.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.application.words_uc import add_words, without_words  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Add everyday words to rows, for search only.")
    parser.add_argument("--row", default="", metavar="ID", help="Node id that gets the words of --add")
    parser.add_argument("--add", default="", help="Words or short phrases, separated by ';'")
    parser.add_argument("--file", default="", help='JSON file: {"<node id>": ["word", ...]}')
    parser.add_argument("--missing", action="store_true", help="List the rows that have no words yet, as JSON")
    parser.add_argument("--kb", default="kb", help="KB directory")
    args = parser.parse_args(argv)
    if (bool(args.row and args.add) + bool(args.file) + args.missing) != 1 or bool(args.row) != bool(args.add):
        print("FAIL words give --row with --add, or --file, or --missing", file=sys.stderr)
        return 2
    try:
        ctx = load_kb_context(args.kb, sources="skip")
        if args.missing:
            print(json.dumps(without_words(ctx.codec.read(str(ctx.dump_dir)), ctx.pack), ensure_ascii=False, indent=1))
            return 0
        given = json.loads(Path(args.file).read_text(encoding="utf-8")) if args.file else {args.row: args.add.split(";")}
        if not isinstance(given, dict) or not all(isinstance(v, list) and all(isinstance(w, str) for w in v) for v in given.values()):
            raise ValueError("--file must hold an object of lists of words")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL words {exc}", file=sys.stderr)
        return 1
    done = add_words(ctx.codec, str(ctx.dump_dir), ctx.pack, given)
    for error in done.errors:
        print(f"FAIL words {error}", file=sys.stderr)
    if done.ok:
        print(f"ok words rows={done.rows} new={done.words}; run build.py, then review them")
    return 0 if done.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
