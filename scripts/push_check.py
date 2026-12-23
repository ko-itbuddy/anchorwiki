"""Stops a `git push` that would bring a knowledge base into a public repository.

  uv run scripts/push_check.py --install --kb DIR       puts the check into the KB's repository (init.py and update.py do it too)
  uv run scripts/push_check.py --remove --kb DIR        takes it out, and update.py does not put it back
  uv run scripts/push_check.py --not-public ADDRESS     you know that this repository is not public, though nobody could find out

Git starts it as `--hook REMOTE ADDRESS`. It looks at the commits that are pushed. Only when they hold a KB
that does not say `visibility = "public"` does it ask the server, without a login, whether it shows the
repository to anyone. --remove and --not-public answer to a person only, in a terminal.
Exit codes: 0 = go on, 1 = it did not work, 3 = the push stops, 4 = only a person can do this.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.peers import read_identity  # noqa: E402
from kagkit.adapters.push_answers import AnswersOfThisUser  # noqa: E402
from kagkit.adapters.vcs.public_remote import AnonymousQuestion  # noqa: E402
from kagkit.adapters.vcs.push_hook import LINE, GitPushedTrees, GitPushHook, kbs_in_checkout, pushed_repository  # noqa: E402
from kagkit.adapters.vcs.trust import quoted  # noqa: E402
from kagkit.application.push_check_uc import judge_push, keep_hook, public_addresses  # noqa: E402
from kagkit.domain.model import UntrustedRepositoryError  # noqa: E402
from kagkit.domain.peers import PUBLIC  # noqa: E402
from kagkit.domain.publicity import Address, Commands, address_of, unseen_text  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

STOP, ONLY_A_PERSON = 3, 4  # the hook file lets a push go on, with a warning, when this program does not start at all
WINDOWS = os.name == "nt"
_PROBLEMS = (OSError, ValueError, RuntimeError, UntrustedRepositoryError)


def agrees(question: str) -> bool | None:
    """The answer of a person in a terminal; None when nobody sits there."""
    if not sys.stdin.isatty():
        return None
    print(f"{question} [y/N] ", end="", flush=True)
    return sys.stdin.readline().strip().lower() in ("y", "yes")


def may_declare_public(kb: Path) -> bool | None:
    """Asked before `visibility = "public"` is written."""
    return agrees(
        f"{kb}\n이 지식 베이스의 내용과 지금까지의 이력 전체를 누구나 읽어도 됩니까? 한 번 공개된 것은 되돌릴 수 없습니다.\n"
        "May anyone read everything in this knowledge base and its whole history? What was public once cannot be taken back."
    )


def refused_public(command: str, answer: bool | None) -> int:
    """What to say when `may_declare_public` gave no yes; the exit code."""
    why = "it was not agreed to" if answer is False else "only a person can say so, in a terminal"
    print(f"FAIL {command} the knowledge base was not declared public: {why}; nothing was changed", file=sys.stderr)
    return ONLY_A_PERSON


def _line(option: str, kb_dir: Path) -> str:
    return f"uv run scripts/push_check.py {option} --kb {quoted(str(kb_dir))}"


def _foreign(kb_dir: Path) -> str:
    return (
        f"WARN push check: the repository of {kb_dir} has a pre-push hook or hook folder of its own, which was left alone, so a push to a "
        "public repository is NOT stopped yet. Add this one line to that pre-push hook, right after its first line (it is for a "
        f"hook written for sh):\n{LINE}\nor, if you do not want the check: {_line('--remove', kb_dir)}"
    )


def keep_push_check(kb_dir: Path) -> None:
    """Put the check in where it is missing, and say so in one line. Never ends the command that calls it."""
    try:
        done = keep_hook(GitPushHook(kb_dir, ROOT), AnswersOfThisUser())
    except _PROBLEMS as exc:
        print(f"WARN push check: it could not be put in: {exc}", file=sys.stderr)
        return
    if done == "put":
        print(
            "note push check: from now on `git push` stops when it would bring this knowledge base into a public repository; "
            f"to take the check out: {_line('--remove', kb_dir)}"
        )
    elif done == "foreign":
        print(_foreign(kb_dir), file=sys.stderr)


def missing_push_check(kb_dir: Path) -> str:
    """One line for `check.py`, which changes nothing; "" when all is well."""
    try:
        hook = GitPushHook(kb_dir, ROOT)
        if not hook.repository or AnswersOfThisUser().is_off(hook.repository) or hook.state() == "there":
            return ""
    except _PROBLEMS:
        return ""  # other commands say what is wrong with the repository
    return f"WARN push check: a push of this knowledge base to a public repository would not be stopped here; run {_line('--install', kb_dir)}"


def already_public(kb_dir: Path) -> str:
    """One line for `update.py`, which has a network: the repository may have been made public after the last push."""
    try:
        if read_identity(kb_dir).visibility == PUBLIC:
            return ""
        found = public_addresses(GitPushHook(kb_dir, ROOT), AnonymousQuestion(), WINDOWS)
    except _PROBLEMS:
        return ""
    if not found:
        return ""
    return (
        f"WARN push check: {', '.join(found)} is a public repository and this knowledge base is not declared public. Anyone can read "
        "what was pushed there. Make the repository private on the service, or, if anyone may read it, declare it yourself in a "
        f"terminal: uv run scripts/peers.py name --visibility public --kb {quoted(str(kb_dir))}"
    )


def _commands(folders: Sequence[str], address: Address) -> Commands:
    """They work in any folder: the person stands in the repository of the KB, not in ours."""
    return Commands(
        [f"{_start()}peers.py name --visibility public --kb {quoted(str(pushed_repository() / folder))}" for folder in folders],
        f"{_start()}push_check.py --not-public {quoted(address.shown)}",
    )


def _start() -> str:
    return f"uv run --project {quoted(str(ROOT))} {quoted(str(ROOT / 'scripts'))}{os.sep}"


def _accept() -> list[str]:
    return [f"{_start()}trust.py --kb {quoted(str(kb))}" for kb in kbs_in_checkout(pushed_repository())]


def _hook(pushed_to: str) -> int:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")  # names of branches
    judged = judge_push(
        sys.stdin.read().splitlines(), pushed_to, GitPushedTrees(pushed_repository()), AnonymousQuestion(), AnswersOfThisUser(),
        _commands, _accept, WINDOWS,
    )
    if judged.said:
        print(judged.said, file=sys.stderr)
    return STOP if judged.stop else 0


def _install(kb_dir: Path) -> int:
    hook, answers = GitPushHook(kb_dir, ROOT), AnswersOfThisUser()
    if not hook.repository:
        print(f"FAIL push_check {kb_dir} lies in no git repository", file=sys.stderr)
        return 1
    answers.set_off(hook.repository, False)
    if keep_hook(hook, answers) == "foreign":
        print(_foreign(kb_dir), file=sys.stderr)
        return 1
    print(f"ok push_check is in {hook.repository}; to take it out: {_line('--remove', kb_dir)}")
    return 0


def _remove(kb_dir: Path) -> int:
    hook = GitPushHook(kb_dir, ROOT)
    if not hook.repository:
        print(f"FAIL push_check {kb_dir} lies in no git repository", file=sys.stderr)
        return 1
    if not sys.stdin.isatty():
        print("FAIL push_check --remove answers to a person only, in a terminal; nothing was changed", file=sys.stderr)
        return ONLY_A_PERSON
    AnswersOfThisUser().set_off(hook.repository, True)
    gone = hook.take_out()
    print(f"ok push_check {'was taken out of' if gone else 'was not in'} {hook.repository}; to put it in again: {_line('--install', kb_dir)}")
    return 0


def _not_public(given: str) -> int:
    address = address_of(given, WINDOWS)
    if address is None:
        print("FAIL push_check this is a folder on this computer, which is not asked about", file=sys.stderr)
        return 1
    answer = agrees(
        f"{address.shown}\n허락받은 사람만 읽을 수 있는 저장소가 확실합니까? 공개 저장소로 확인되면 그래도 멈춥니다.\n"
        "Are you sure that only people who were let in can read this repository? A push still stops when it turns out to be public."
    )
    if not answer:
        why = "it was not agreed to" if answer is False else "only a person can say so, in a terminal"
        print(f"FAIL push_check {why}; nothing was changed", file=sys.stderr)
        return ONLY_A_PERSON
    AnswersOfThisUser().say_not_public(address.shown)
    print(f"ok push_check when nobody can find out about {address.shown}, a push goes on from now on")
    return 0


def main(argv: list[str] | None = None) -> int:
    # Without short forms: the guard hook knows the options by their names.
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--install", action="store_true", help="put the check in")
    what.add_argument("--remove", action="store_true", help="take the check out")
    what.add_argument("--not-public", metavar="ADDRESS", help="answer for one repository")
    what.add_argument("--hook", nargs=2, metavar=("REMOTE", "ADDRESS"), help="git's own call")
    parser.add_argument("--kb", default="kb", help="KB directory")
    args = parser.parse_args(argv)
    try:
        if args.hook:
            try:
                return _hook(args.hook[1])
            except Exception as exc:  # noqa: BLE001 - what nobody could look at does not go up
                address = address_of(args.hook[1], WINDOWS) or Address("?")
                print(unseen_text(address, f"{type(exc).__name__}: {exc}", [], ""), file=sys.stderr)
                return STOP
        if args.not_public is not None:
            return _not_public(args.not_public)
        kb_dir = Path(args.kb).resolve()
        if not (kb_dir / "kb.toml").is_file():
            print(f"FAIL push_check {kb_dir} is no knowledge base", file=sys.stderr)
            return 1
        return _install(kb_dir) if args.install else _remove(kb_dir)
    except _PROBLEMS as exc:
        print(f"FAIL push_check {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
