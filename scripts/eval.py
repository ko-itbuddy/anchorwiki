"""CLI: uv run scripts/eval.py [--kb DIR] [--eval PATH ...] [--show]

Without --eval it runs `eval.json` beside the KB folder and every `eval.*.json` there.
Exit 1 when a set scores below its floor.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.application.eval_uc import WORN_OUT, SetScore, count_blind_use, parse_set, run_eval, words_version  # noqa: E402
from scripts._wiring import closes_snapshots, load_kb_context, make_evidence_adapters  # noqa: E402


def _line(score: SetScore, counts: dict[str, int]) -> str:
    parts = []
    if score.answerable:
        parts += [f"{name}={counts[name]}/{score.answerable}" for name in ("first", "first5", "first20")]
    if score.empty:
        parts.append(f"nothing={counts['nothing']}/{score.empty}")
    if score.citing:
        parts.append(f"cited={counts['cited']}/{score.citing}")
    return " ".join(parts)


@closes_snapshots("eval")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score KB retrieval with and without word groups.")
    parser.add_argument("--kb", default="kb", help="KB directory")
    parser.add_argument("--eval", dest="eval_paths", action="append", default=None, help="Path to a question set; can be repeated")
    parser.add_argument("--show", action="store_true", help="Print the questions of a blind set too: it is not blind for you after that")
    args = parser.parse_args(argv)

    try:
        ctx = load_kb_context(args.kb)
        beside = ctx.kb_dir.parent
        paths = [Path(p) for p in args.eval_paths or ()] or [p for p in (beside / "eval.json", *sorted(beside.glob("eval.*.json"))) if p.is_file()]
        if not paths:
            raise ValueError(f"file not found: {beside / 'eval.json'}")
        sets = [parse_set(p.name, json.loads(p.read_text(encoding="utf-8"))) for p in paths]
        scores = run_eval(
            fs=ctx.fs, codec=ctx.codec, store=ctx.store, clock=ctx.clock, pack=ctx.pack,
            evidence_adapters=make_evidence_adapters(ctx.kb_dir), kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), sets=sets,
        )
        version = words_version(ctx.store.load_all(without=("evidence",)))
        met = {s.name: count_blind_use(ctx.fs, str(ctx.kb_dir), s, version) for s in sets if s.blind}
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL eval {exc}", file=sys.stderr)
        return 1

    for score in scores:
        if score.name not in met or args.show:
            print("\n".join(score.details))
        kind = " blind" if score.name in met else ""
        print(f"{'FAIL' if score.below else 'ok'} eval {score.name}{kind} {_line(score, score.aligned)}")
        print(f"  without word groups: {_line(score, score.plain)}")
        for miss in score.below:
            print(f"FAIL eval {score.name} is below its floor: {miss}", file=sys.stderr)
        if met.get(score.name, 0) >= WORN_OUT:
            print(
                f"WARN eval {score.name} has met {met[score.name]} versions of the words on this machine: "
                "it measures the tuning now. Have new questions written by someone who has not seen the words.",
                file=sys.stderr,
            )
    return 1 if any(s.below for s in scores) else 0


if __name__ == "__main__":
    raise SystemExit(main())
