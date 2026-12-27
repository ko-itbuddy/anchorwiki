"""Accept what a KB needs on this machine: folders outside its repository and unusual git settings.

  uv run scripts/trust.py                      asks about every folder that waits, one after the other   (short: anc trust)
  uv run scripts/trust.py --kb DIR             shows each one and asks yes or no   (short: anc trust --kb DIR)
  uv run scripts/trust.py --kb DIR --also DIR ...   shows what all of them need, numbered; you type the numbers, or all
  uv run scripts/trust.py --list               the folders accepted on this machine
  uv run scripts/trust.py --remove FOLDER      takes back everything accepted for this folder
  uv run scripts/trust.py --remove-missing     shows the accepted folders that are gone and asks once

It answers to a person only: without a terminal it changes nothing, prints what is open and ends
with 4. Nothing is fetched. "Yes" writes one line to trusted-folders.txt in your own settings.
Exit codes: 0 = nothing is open, 1 = the KB or the list cannot be used, 4 = something is still open.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("trust", packages=True)  # before an import that such a Python cannot do

from kagkit.adapters.ai_session import session_here  # noqa: E402
from kagkit.adapters.vcs.questions import open_questions, refusal  # noqa: E402
from kagkit.adapters.vcs.waiting import no_longer_waiting, waiting  # noqa: E402
from kagkit.adapters.vcs.trust import Question, accepted, is_trusted, missing, remember, spelled, take_back, trust_file, written_by_others  # noqa: E402
from scripts._output import in_full  # noqa: E402
from scripts._terminal import answered, somebody_there  # noqa: E402
from scripts._wiring import _NotGiven, add_kb_option, closes_snapshots, what_is_open  # noqa: E402


def _may_ask(question: Question) -> bool:
    """Shows all that a yes would accept. False, and the reason on the screen, when no yes may be asked for."""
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
    return True


def _what_is_open(kb_dir: Path) -> list[Question]:
    """`what_is_open`; of a folder that is a checkout and no knowledge base, what git asks before it starts there."""
    if not os.path.lexists(kb_dir / "kb.toml") and os.path.lexists(kb_dir / ".git"):
        return open_questions(kb_dir, [])
    return what_is_open(kb_dir)


def _says_yes(question: Question) -> bool:
    if not _may_ask(question):
        return False
    return answered("Accept it on this machine? [y/N] ").lower() in ("y", "yes")


def _accept(question: Question) -> None:
    remember(question.folder, question.facts)
    if not is_trusted(question.folder, question.facts):
        raise ValueError(written_by_others() or f"{trust_file()} does not hold what was written to it")


def _ask(kb_dir: Path) -> int:
    asked: set[tuple[Path, tuple[str, ...]]] = set()
    left = 0
    print(f"For the knowledge base {spelled(kb_dir)}:")
    # Again after the answers: behind an accepted folder there may be something new to ask.
    while fresh := [q for q in _what_is_open(kb_dir) if (q.folder, q.facts) not in asked]:
        for question in fresh:
            asked.add((question.folder, question.facts))
            if not _says_yes(question):
                left += 1
                continue
            _accept(question)
            print("ok accepted")
    print()
    if left:
        print(f"{left} not accepted: commands for this knowledge base go on ending with 4")
        return 4
    print(f"ok nothing is open for {spelled(kb_dir)}")
    return 0


def _chosen(count: int) -> set[int]:
    """The numbers that the person types, or "all" for every one on the screen. Anything else accepts nothing, so nothing is guessed:
    a "y" says yes to one thing elsewhere and may not stand for several here."""
    while True:
        words = answered("\nType the numbers to accept on this machine, such as 1 3, or all. Only Enter accepts none: ").replace(",", " ").split()
        if [word.lower() for word in words] == ["all"]:
            return set(range(1, count + 1))
        if all(word.isdigit() and len(word) < 6 and 1 <= int(word) <= count for word in words):
            return {int(word) for word in words}
        if [word.lower() for word in words] in (["y"], ["yes"]):
            print(f"Nothing was accepted: type all for the {count} thing(s) above, or the numbers.")
        else:
            print(f"Nothing was accepted: only all, or numbers from 1 to {count}, count.")


def _ask_for_several(kb_dirs: list[Path]) -> int:
    asked: set[tuple[Path, tuple[str, ...]]] = set()
    broken: set[Path] = set()
    while True:
        # Again after the answers: behind an accepted folder there may be something new to ask.
        fresh: dict[tuple[Path, tuple[str, ...]], tuple[Question, list[Path]]] = {}
        for kb_dir in kb_dirs:
            if kb_dir in broken:
                continue
            try:
                questions = _what_is_open(kb_dir)
            except Exception as exc:  # noqa: BLE001 - one that cannot be read does not hold up the others
                print(f"FAIL trust {spelled(kb_dir)}: {exc}", file=sys.stderr)
                broken.add(kb_dir)
                continue
            for question in questions:
                if (question.folder, question.facts) not in asked:
                    fresh.setdefault((question.folder, question.facts), (question, []))[1].append(kb_dir)
        if not fresh:
            break
        numbered: list[Question] = []
        for question, needed_by in fresh.values():
            asked.add((question.folder, question.facts))
            print(f"\n--- for {', '.join(spelled(kb_dir) for kb_dir in needed_by)}")
            if _may_ask(question):
                numbered.append(question)
                print(f"[{len(numbered)}] {spelled(question.folder)}")
        for number in sorted(_chosen(len(numbered))) if numbered else ():
            _accept(numbered[number - 1])
            print(f"ok accepted [{number}] {spelled(numbered[number - 1].folder)}")
    print()
    left = [kb_dir for kb_dir in kb_dirs if kb_dir not in broken and _what_is_open(kb_dir)]
    for kb_dir in kb_dirs:
        if kb_dir not in broken:
            print(f"{'something is still open' if kb_dir in left else 'ok nothing is open'} for {spelled(kb_dir)}")
    if gone := missing(accepted()):
        print(f"\nAccepted before, and not on this machine now (--remove-missing takes them out of the list):\n{_shown(sorted(set(gone)))}")
    return 1 if broken else 4 if left else 0


def _ask_waiting(folders: list[Path]) -> int:
    """One folder after the other and each thing by itself: no answer accepts more than what stands on the screen."""
    print(f"{len(folders)} folder(s) to look at. A session put each on the list when a command was refused there; "
          "nothing else of the list is believed. Where you do not know a folder, answer no.")
    code = 0
    for number, folder in enumerate(folders, 1):
        print(f"\n=== {number} of {len(folders)}")
        if not (os.path.lexists(folder / "kb.toml") or os.path.lexists(folder / ".git")):
            print(f"ok nothing is there any more, taken off the list: {spelled(folder)}")
        else:
            try:
                if result := _ask(folder):
                    code = max(code, result)
                    continue  # it stays on the list
            except Exception as exc:  # noqa: BLE001 - one that cannot be read does not hold up the others
                print(f"FAIL trust {spelled(folder)}: {exc}", file=sys.stderr)
                code = max(code, 1)
                continue
        no_longer_waiting([folder])  # at once: stopping later keeps what is done
    return code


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
    if answered("Take all of them out of the list? [y/N] ").lower() not in ("y", "yes"):
        print("\nnothing was changed")
        return 0
    print(f"ok took back {take_back(gone)} line(s)")
    return 0


@closes_snapshots("trust")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_kb_option(parser, required=False, reads=True)
    parser.add_argument("--also", nargs="+", default=[], metavar="KB", help="more KB folders to ask about in the same run")
    what = parser.add_mutually_exclusive_group()
    what.add_argument("--list", action="store_true", help="show the folders accepted on this machine")
    what.add_argument("--remove", metavar="FOLDER", help="take back everything accepted for this folder")
    what.add_argument("--remove-missing", action="store_true", help="show the accepted folders that are gone and ask once whether to take them out")
    args = parser.parse_args(argv)
    if args.also and (args.list or args.remove or args.remove_missing):
        parser.error("--also goes with --kb only")
    kb_dir, person = Path(args.kb).resolve(), somebody_there() and not session_here()
    every = isinstance(args.kb, _NotGiven) and not (args.also or args.list or args.remove or args.remove_missing)
    kb_dirs = list(dict.fromkeys([kb_dir, *(Path(each).resolve() for each in args.also)]))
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
        if every:
            asked_for = waiting()
            if os.path.lexists(kb_dir / "kb.toml") and kb_dir not in asked_for:
                asked_for.insert(0, kb_dir)  # the wiki of the folder that the person stands in
            if not asked_for:
                print("ok nothing waits for your yes on this computer")
                return 0
            if person:
                return _ask_waiting(asked_for)
            kb_dirs = [folder for folder in asked_for if os.path.lexists(folder)]  # only shown, and the list stays as it is
        if person and args.also:
            return _ask_for_several(kb_dirs)
        if person:
            if not (result := _ask(kb_dir)):
                no_longer_waiting([kb_dir])
            return result
        code = 0
        for each in kb_dirs:
            if questions := _what_is_open(each):
                print(f"FAIL trust {refusal(each, questions)}", file=sys.stderr)
                code = 4
            else:
                print(f"ok nothing is open for {spelled(each)}")
        return code
    except KeyboardInterrupt:
        print("\nstopped; what you accepted before is kept")
        return 4
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL trust {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
