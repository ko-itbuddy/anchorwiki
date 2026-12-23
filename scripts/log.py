"""CLI: uv run scripts/log.py index [--kb KB]

The work log: one file per day in the folder `log` of a knowledge base with the pack work-log. See docs/work-log.md.

Exit codes: 0 all lines are in, 1 nothing was written into the knowledge base, 2 wrong use,
5 some lines were left out and named, the others are in.
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.application.log_index_uc import CannotIndex, Indexed, index_log  # noqa: E402
from kagkit.domain.peers import PRIVATE  # noqa: E402
from scripts._wiring import add_kb_option, closes_snapshots, load_kb_context, make_evidence_adapters, make_vcs_by_kind  # noqa: E402

PARTLY = 5
_LETTERS = "abcdefghijkmnpqrstuvwxyz23456789"  # without those that look alike


def new_line_id() -> str:
    return "".join(random.choices(_LETTERS, k=4))


def _tell(done: Indexed) -> int:
    for doc, number, line_id in done.new_ids:
        print(f"{doc}:{number}: ^{line_id} was written at its end")
    for wrong in done.wrong:
        more = "; the line was left out, and the value still stands in the file" if wrong.hidden else ""
        print(f"{wrong.doc}:{wrong.line}: {wrong.why}{more}", file=sys.stderr)
    for doc in done.unread:
        print(f"{doc}: cannot be read as UTF-8 text; left out", file=sys.stderr)
    for said in done.refused:
        print(said, file=sys.stderr)
    for name in done.skipped:
        print(f"note {name} is no day like 2026-12-14.md; skipped")
    for node in done.gone:
        print(
            f"note {node}: its line is not in the log any more. The row stays and is not shown as current; "
            f"to take it out: delete.py 'node:{node}' --reason TEXT --apply")
    for key in done.kept:
        print(f"note {key}: its line does not say this any more; the row stays, because it was reviewed")
    left = len(done.wrong) + len(done.unread) + len(done.refused)
    changed = f"{done.rows} row(s) written, {done.removed} removed" if done.rows or done.removed else "nothing to change"
    print(f"{'ok' if done.whole else 'PARTLY'} log index: {done.lines} line(s) in, {left} left out; {changed}")
    if done.rows or done.removed:
        print("next: uv run scripts/build.py --kb <dir>")
    return 0 if done.whole else PARTLY


@closes_snapshots("log")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The work log of a knowledge base with the pack work-log (docs/work-log.md).")
    verbs = parser.add_subparsers(dest="verb", required=True)
    index = verbs.add_parser("index", help="turn the lines of log/YYYY-MM-DD.md into rows; needs neither git nor the network")
    add_kb_option(index)
    args = parser.parse_args(argv)

    try:
        ctx = load_kb_context(args.kb, sources="skip")
        if ctx.cfg.identity.visibility != PRIVATE:
            raise CannotIndex(
                "a work log goes only into a knowledge base that says it is private: "
                "uv run scripts/peers.py name --visibility private --kb <dir>")
        return _tell(index_log(
            ctx.fs, ctx.codec, ctx.pack, make_vcs_by_kind(), make_evidence_adapters(ctx.kb_dir),
            kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), new_id=new_line_id))
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        print(f"FAIL log index: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
