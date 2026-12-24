"""Accept what a KB needs on this machine: folders outside its repository and unusual git settings.

  uv run scripts/trust.py --kb DIR             shows each one and asks yes or no   (short: anc trust --kb DIR)
  uv run scripts/trust.py --list               the folders accepted on this machine
  uv run scripts/trust.py --remove FOLDER      takes back everything accepted for this folder
  uv run scripts/trust.py --remove-missing     shows the accepted folders that are gone and asks once

It answers to a person only: without a terminal it changes nothing, prints what is open and ends
with 4. Nothing is fetched. "Yes" writes one line to trusted-folders.txt in your own settings.
Exit codes: 0 = nothing is open, 1 = the KB or the list cannot be used, 4 = something is still open.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("trust")  # before an import that such a Python cannot do

from kagkit.adapters.vcs.questions import refusal  # noqa: E402
from kagkit.adapters.vcs.trust import Question, accepted, is_trusted, missing, remember, spelled, take_back, trust_file, written_by_others  # noqa: E402
from scripts._output import in_full  # noqa: E402
from scripts._wiring import add_kb_option, closes_snapshots, what_is_open  # noqa: E402


def _says_yes(question: Question) -> bool:
    if not in_full(f"\n{question.why if question.too_much else question.whole or question.why}"):
        print("No yes is asked for here: a part of this is hidden, because the output does not go to a terminal. Run it in a terminal window.")
        return False
    if not question.line:
        print(question.UNSHOWABLE)
        return False
    if question.too_much:
        print(
            f"No yes is asked for here: {question.too_much}. If you know all of it, "
            f"add this line to {trust_file()} yourself:\n  {question.line}"
        )
        return False
    print("Accept it on this machine? [y/N] ", end="", flush=True)
    return sys.stdin.readline().strip().lower() in ("y", "yes")


def _ask(kb_dir: Path) -> int:
    asked: set[tuple[Path, tuple[str, ...]]] = set()
    left = 0
    print(f"For the knowledge base {spelled(kb_dir)}:")
    # Again after the answers: behind an accepted folder there may be something new to ask.
    while fresh := [q for q in what_is_open(kb_dir) if (q.folder, q.facts) not in asked]:
        for question in fresh:
            asked.add((question.folder, question.facts))
            if not _says_yes(question):
                left += 1
                continue
            remember(question.folder, question.facts)
            if not is_trusted(question.folder, question.facts):
                raise ValueError(written_by_others() or f"{trust_file()} does not hold what was written to it")
            print("ok accepted")
    print()
    if left:
        print(f"{left} not accepted: commands for this knowledge base go on ending with 4")
        return 4
    print(f"ok nothing is open for {spelled(kb_dir)}")
    return 0


def _shown(folders: list[str]) -> str:
    return "\n".join(spelled(folder) + (f" ({count} times)" if count > 1 else "") for folder, count in sorted(Counter(folders).items()))


def _remove_missing() -> int:
    there = accepted()
    gone = set(missing(there))
    if not gone:
        print("ok no accepted folder is missing")
        return 0
    print(_shown([folder for folder in there if folder in gone]))
    print(f"\nThese {len(gone)} folder(s) are not on this machine now. A drive that is not connected looks the same.")
    print("What is taken back is asked about again when a knowledge base needs it.")
    print("Take all of them out of the list? [y/N] ", end="", flush=True)
    if sys.stdin.readline().strip().lower() not in ("y", "yes"):
        print("\nnothing was changed")
        return 0
    print(f"ok took back {take_back(gone)} line(s)")
    return 0


@closes_snapshots("trust")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_kb_option(parser, required=False)
    what = parser.add_mutually_exclusive_group()
    what.add_argument("--list", action="store_true", help="show the folders accepted on this machine")
    what.add_argument("--remove", metavar="FOLDER", help="take back everything accepted for this folder")
    what.add_argument("--remove-missing", action="store_true", help="show the accepted folders that are gone and ask once whether to take them out")
    args = parser.parse_args(argv)
    kb_dir, person = Path(args.kb).resolve(), sys.stdin.isatty()
    try:
        if args.list:
            if folders := accepted():
                print(_shown(folders))
            return 0
        if (args.remove or args.remove_missing) and not person:
            print(f"FAIL trust --remove{'-missing' if args.remove_missing else ''} changes the list only for a person in a terminal; nothing was changed", file=sys.stderr)
            return 4
        if args.remove_missing:
            return _remove_missing()
        if args.remove:
            gone = take_back({args.remove}) or take_back({str(Path(args.remove).resolve())})
            print(f"ok took back {gone} line(s)" if gone else "FAIL trust this folder is not in the list; see --list")
            return 0 if gone else 1
        if person:
            return _ask(kb_dir)
        if questions := what_is_open(kb_dir):
            print(f"FAIL trust {refusal(kb_dir, questions)}", file=sys.stderr)
            return 4
        print(f"ok nothing is open for {spelled(kb_dir)}")
        return 0
    except KeyboardInterrupt:
        print("\nstopped; what you accepted before is kept")
        return 4
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL trust {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
