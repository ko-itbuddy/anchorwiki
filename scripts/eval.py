"""CLI: uv run scripts/eval.py [--kb DIR] [--eval PATH ...] [--quick | --global] [--show]

Without --eval it runs `eval.json` beside the KB folder and every `eval.*.json` there, and `questions.jsonl` in the KB folder.
Exit 1 when a set scores below its floor; stderr then names the questions that the floor does not count.
Of a blind set it gives their number only, unless --show is set.
With --quick or --global that search of query.py is scored: a rank is then the number of the place that shows
the row, and the floors, which are written for the usual search, are left out.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("eval", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.cache.passing_folder import passing_folder  # noqa: E402
from gungye_wiki.adapters.cache.view_cache import program_id  # noqa: E402
from gungye_wiki.adapters.kept_files import read_kept  # noqa: E402
from gungye_wiki.adapters.questions_file import QUESTIONS_FILE, QuestionsFile  # noqa: E402
from gungye_wiki.adapters.store.bigram import match_expr  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.application.eval_searches import GLOBAL, QUICK, USUAL  # noqa: E402
from gungye_wiki.application.eval_uc import WORN_OUT, SetScore, count_blind_use, parse_set, run_eval, search_version  # noqa: E402
from gungye_wiki.application.missing_text_uc import missing_texts  # noqa: E402
from gungye_wiki.domain.derived import compute_fingerprint  # noqa: E402
from gungye_wiki.domain.model import UntrustedRepositoryError  # noqa: E402
from scripts._wiring import add_kb_option, closes_snapshots, load_kb_context, make_evidence_adapters, named_row  # noqa: E402

NAMED = 20  # questions of one set that are named when it fails


def _line(score: SetScore, counts: dict[str, int]) -> str:
    parts = []
    if score.answerable:
        parts += [f"{name}={counts[name]}/{score.answerable}" for name in ("first", "first5", "first20", "leads")]
    if score.empty:
        parts.append(f"nothing={counts['nothing']}/{score.empty}")
    if score.citing:
        parts.append(f"cited={counts['cited']}/{score.citing}")
    return " ".join(parts)


def _name_lost(score: SetScore, hidden: bool) -> None:
    """Say on stderr which questions lost their place; `hidden`: say how many, not which."""
    count = len(score.lost)
    if not count:
        return
    start = f"FAIL eval {score.name}"
    if hidden:
        said = "question lost its place; --show prints it" if count == 1 else "questions lost their place; --show prints them"
        print(f"{start}: {count} {said}", file=sys.stderr)
        return
    for line in score.lost[:NAMED]:
        print(f"{start}: {line}", file=sys.stderr)
    if count > NAMED:
        print(f"{start}: {count} questions lost their place; the first {NAMED} are above", file=sys.stderr)


@closes_snapshots("eval")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score KB retrieval as it is, with all everyday words reviewed, without them, and without word groups.")
    add_kb_option(parser, reads=True)
    parser.add_argument("--eval", dest="eval_paths", action="append", default=None, help="Path to a question set; can be repeated")
    parser.add_argument("--show", action="store_true", help="Print the questions of a blind set too: it is not blind for you after that")
    parser.add_argument("--offline", "--no-fetch", dest="offline", action="store_true", help="Score local dumps and index only without reading git sources")
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--quick", dest="search", action="store_const", const=QUICK, default=USUAL, help="Score `query.py --quick` instead of the usual search")
    which.add_argument("--global", dest="search", action="store_const", const=GLOBAL, help="Score `query.py --global`; the KB needs calculated groups")
    args = parser.parse_args(argv)

    try:
        ctx = load_kb_context(args.kb, sources="skip" if args.offline else "read")
        beside = ctx.kb_dir.parent
        paths = [Path(p) for p in args.eval_paths or ()] or [p for p in (beside / "eval.json", *sorted(beside.glob("eval.*.json"))) if p.is_file()]
        kept = [] if args.eval_paths else QuestionsFile(ctx.kb_dir).read()
        if not paths and not kept:
            raise ValueError(f"file not found: {beside / 'eval.json'}")
        # A set that lies beside the KB folder may have come with it; one that is named was chosen by whoever names it.
        texts = [(p, p.read_text(encoding="utf-8") if args.eval_paths else read_kept(beside, p.name)) for p in paths]
        sets = [parse_set(p.name, json.loads(text)) for p, text in texts]
        with ctx.codec.look(str(ctx.dump_dir)) as unit:
            rows = unit.everything()
            # The kept questions outlive their items: a deleted one is not asked.
            there = {n["id"] for n in rows.table("node")}
            if kept := [q for q in kept if there & set(q["expected"])]:
                sets.append(parse_set(QUESTIONS_FILE, kept))
            for item in (q for s in sets for q in s.questions if "expected" in q):
                item["expected"] = [named_row(ctx, i, rows=rows) or i for i in item["expected"]]
        if args.offline:
            print("WARN eval --offline: skipped source/evidence freshness checks (local dumps only)", file=sys.stderr)
            if missing := missing_texts(ctx.codec, str(ctx.dump_dir)):
                print(f"WARN eval scores may be lower: {missing.sentence(str(ctx.kb_dir))}", file=sys.stderr)
        if ctx.store.fingerprint() != compute_fingerprint(ctx.pack.raw_fingerprint, ctx.codec.fingerprint(str(ctx.dump_dir))):
            print("WARN eval the index of this KB is missing or older than its dumps or this program: run build.py. "
                  "The scores below are of the dumps.", file=sys.stderr)
        with passing_folder("kag-eval-") as folder:
            scores = run_eval(
                fs=ctx.fs, codec=ctx.codec, clock=ctx.clock, pack=ctx.pack, stores=lambda name: SqliteStore(str(Path(folder) / f"{name}.db")),
                evidence_adapters={} if args.offline else make_evidence_adapters(ctx.kb_dir), kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), sets=sets,
                search=args.search, match=match_expr, grouper=ctx.cfg.grouper,
            )
        with ctx.codec.look(str(ctx.dump_dir)) as unit:
            version = search_version(unit.everything(), program_id())
        met = {s.name: count_blind_use(ctx.fs, str(ctx.kb_dir), s, version) for s in sets if s.blind}
    except UntrustedRepositoryError as exc:
        hint = "" if args.offline else " To score local dumps only, pass --offline."
        print(f"FAIL eval {exc}{hint}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL eval {exc}", file=sys.stderr)
        return 1

    for score in scores:
        if score.name not in met or args.show:
            print("\n".join(score.details))
        kind = (" blind" if score.name in met else "") + (f" --{args.search}" if args.search != USUAL else "")
        print(f"{'FAIL' if score.below else 'ok'} eval {score.name}{kind} {_line(score, score.aligned)}")
        print(f"  if a review passed every unreviewed everyday word: {_line(score, score.passed)}")
        print(f"  without everyday words: {_line(score, score.bare)}")
        print(f"  without word groups: {_line(score, score.plain)}")
        for miss in score.below:
            print(f"FAIL eval {score.name} is below its floor: {miss}", file=sys.stderr)
        _name_lost(score, hidden=score.name in met and not args.show)
        if met.get(score.name, 0) >= WORN_OUT:
            print(
                f"WARN eval {score.name} has met {met[score.name]} versions of the search (words, rules or weights) on this machine: "
                "it measures the tuning now. Have new questions written by someone who has seen neither the words nor these questions.",
                file=sys.stderr,
            )
    return 1 if any(s.below for s in scores) else 0


if __name__ == "__main__":
    raise SystemExit(main())
