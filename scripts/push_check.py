"""Stops a `git push` that would bring a knowledge base into a public repository.

  uv run scripts/push_check.py --status [--kb DIR]      whether the check holds here, and why
  uv run scripts/push_check.py --off [--kb DIR]         switches it off for the repository of this KB, on this computer only
  uv run scripts/push_check.py --off --all              the same for every KB on this computer
  uv run scripts/push_check.py --on [--kb DIR | --all]  the other way; also puts the hook in where it is missing
  uv run scripts/push_check.py --not-public ADDRESS     you know that this repository is not public, though nobody could find out

Git starts it as `--hook REMOTE ADDRESS`. It looks at the commits that are pushed. Only when they hold a KB
that does not say `visibility = "public"` does it ask the server, without a login, whether it shows the
repository to anyone. The check is on by default: init.py and update.py put the hook in. Switching it off, or
on again, and --not-public answer to a person only, in a terminal. The answers lie in the user's own settings.
Exit codes: 0 = go on, 1 = it did not work, 3 = the push stops, 4 = only a person can do this.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from functools import partial
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("push_check", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.peers import read_identity  # noqa: E402
from gungye_wiki.adapters.program import as_commands_for, kind_of, starter, terminal_line  # noqa: E402
from gungye_wiki.adapters.push_answers import AnswersOfThisUser, answers_file  # noqa: E402
from gungye_wiki.adapters.system.kind import windows_paths  # noqa: E402
from gungye_wiki.adapters.vcs.public_remote import AnonymousQuestion  # noqa: E402
from gungye_wiki.adapters.vcs.push_hook import LINE, GitPushedTrees, GitPushHook, by_id, kbs_here, kbs_in_checkout, pushed_repository, shared_git_folder  # noqa: E402
from gungye_wiki.adapters.vcs.git_env import NotAccepted, run_git  # noqa: E402
from gungye_wiki.adapters.vcs.inside import in_same_repository  # noqa: E402
from gungye_wiki.adapters.vcs.trust import quoted, shown  # noqa: E402
from gungye_wiki.application.check_uc import copied_originals  # noqa: E402
from gungye_wiki.application.push_check_uc import came_later, copied_said, judge_push, passages_in_files, keep_hook, public_addresses, pushed_kbs, switched_off  # noqa: E402
from gungye_wiki.domain.model import UntrustedRepositoryError  # noqa: E402
from gungye_wiki.domain.peers import PUBLIC  # noqa: E402
from gungye_wiki.domain.signs import is_commit  # noqa: E402
from gungye_wiki.domain.redaction import mask_values  # noqa: E402
from gungye_wiki.domain.publicity import Address, Commands, address_of, unseen_text  # noqa: E402
from gungye_wiki.ports.push_check import NotSeen  # noqa: E402
from scripts._output import plain_output  # noqa: E402
from scripts._terminal import answered, somebody_there  # noqa: E402
from scripts._wiring import add_kb_option, load_kb_context  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

STOP, ONLY_A_PERSON = 3, 4  # the hook file lets a push go on, with a warning, when this program does not start at all
_LOCAL_CHECK = "gungye-wiki-local-check"
_PROBLEMS = (OSError, ValueError, RuntimeError, UntrustedRepositoryError)


def agrees(question: str) -> bool | None:
    """The answer of a person in a terminal; None when nobody sits there."""
    if not somebody_there():
        return None
    return answered(f"{question} [y/N] ").lower() in ("y", "yes")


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
    return as_commands_for(ROOT, f"uv run scripts/push_check.py {option} --kb {quoted(str(kb_dir))}")


def _foreign(kb_dir: Path, *, read_only: bool = False) -> str:
    prepare = (
        f"run {_line('--on', kb_dir)} to install the companion file (it warns until connected), then " if read_only else ""
    )
    return (
        f"WARN push check: the repository of {kb_dir} has a pre-push hook or hook folder of its own, which was left alone, so a push to a "
        f"public repository is NOT stopped yet; {prepare}add this one line to that pre-push hook, right after its first line (it is for a "
        f"hook written for sh):\n{LINE}\nor, if you do not want the check: {_line('--off', kb_dir)}"
    )


NOT_ON = "a push of this knowledge base to a public repository would not be stopped here"  # it was never switched on


def _is_off(off: str, kb_dir: Path) -> str:
    """One line, for `off` as `switched_off` says it."""
    where, on = ("every knowledge base on this computer", as_commands_for(ROOT, "uv run scripts/push_check.py --on --all")) if off == "all" else (
        "this repository on this computer", _line("--on", kb_dir))
    return f"note push check: it is off for {where}, so a push to a public repository is not stopped; to switch it on: {on}"


def _also_off(folders: Sequence[str], on: str) -> str:
    return (
        f"note push check: a person switched it off for this repository before {', '.join(folders)} came into it, so it is off for "
        f"that knowledge base too, on this computer; to switch it on: {on}"
    )


def keep_push_check(kb_dir: Path, say_off: bool = False) -> None:
    """Put the check in where it is missing, and say so in one line. Never ends the command that calls it."""
    hook, answers, later = GitPushHook(kb_dir, ROOT), AnswersOfThisUser(), []
    try:
        done = keep_hook(hook, answers)
        if done == "off" and not answers.is_off():
            later = came_later(hook.repository, hook.kbs(), answers)
    except _PROBLEMS as exc:
        print(f"WARN push check: it could not be put in: {exc}", file=sys.stderr)
        return
    if done == "put":
        print(
            "note push check: from now on `git push` stops when it would bring this knowledge base into a public repository; "
            f"to switch the check off: {_line('--off', kb_dir)}"
        )
    elif done == "migrated":
        print("note push check: updated the old Git push check hook")
    elif done == "off" and say_off:
        print(_is_off(switched_off(hook.repository, hook.kbs, answers), kb_dir))
    elif later:
        print(_also_off(later, _line("--on", kb_dir)))
    elif done == "foreign":
        print(_foreign(kb_dir), file=sys.stderr)


def missing_push_check(kb_dir: Path) -> str:
    """Read-only advice for check.py and doctor.py. Return an empty string when no advice is needed."""
    try:
        hook = GitPushHook(kb_dir, ROOT)
        if not hook.repository:
            return ""
        if off := switched_off(hook.repository, hook.kbs, AnswersOfThisUser()):
            return _is_off(off, kb_dir)
        state = hook.state()
        if state == "there":
            return ""
        if state == "legacy":
            return _migrate_hook(kb_dir)
        if state == "foreign":
            return _foreign(kb_dir, read_only=True)
        if state == "companion":
            return _missing_companion(kb_dir)
    except NotAccepted:
        return as_commands_for(ROOT, (
            "WARN push check: it could not be looked at, because the settings of this repository are not accepted yet and git was not started; "
            f"run {terminal_line(f'trust --kb {quoted(str(kb_dir.resolve()))}')}"
        ))
    except _PROBLEMS as exc:
        why = shown(exc, 200).replace("; ", ", ")  # what follows the first one is the command
        return f"WARN push check: it could not be looked at ({why}); run {_line('--status', kb_dir)}"
    return f"WARN push check: {NOT_ON}; run {_line('--on', kb_dir)}"


def _migrate_hook(kb_dir: Path) -> str:
    return f"WARN push check: the old hook still needs to be updated. Run {_line('--on', kb_dir)}"


def _missing_companion(kb_dir: Path) -> str:
    return (f"WARN push check: this pre-push hook already links to the check, but its local companion file is missing or invalid; "
            f"run {_line('--on', kb_dir)} to install it")


def has_no_remote(kb_dir: Path) -> bool:
    """The repository of this knowledge base has no remote at all; False also when that cannot be found out."""
    try:
        return not GitPushHook(kb_dir, ROOT).has_remote()
    except (NotAccepted, *_PROBLEMS):
        return False


def already_public(kb_dir: Path) -> str:
    """One line for `update.py`, which has a network: the repository may have been made public after the last push."""
    try:
        hook = GitPushHook(kb_dir, ROOT)
        if read_identity(kb_dir).visibility == PUBLIC or switched_off(hook.repository, hook.kbs, AnswersOfThisUser()):
            return ""
        found = public_addresses(hook, AnonymousQuestion(), windows_paths())
    except _PROBLEMS:
        return ""
    if not found:
        return ""
    return as_commands_for(ROOT, (
        f"WARN push check: {', '.join(found)} is a public repository and this knowledge base is not declared public. Anyone can read "
        "what was pushed there. Make the repository private on the service, or, if anyone may read it, declare it yourself in a "
        f"terminal: uv run scripts/peers.py name --visibility public --kb {quoted(str(kb_dir))}"
    ))


def _commands(folders: Sequence[str], address: Address) -> Commands:
    """They work in any folder: the person stands in the repository of the KB, not in ours."""
    return Commands(
        [f"{_start('peers.py')} name --visibility public --kb {quoted(str(pushed_repository() / folder))}" for folder in folders],
        f"{_start('push_check.py')} --not-public {quoted(address.shown)}",
    )


def _start(script: str) -> str:
    """The whole path between the quotes: PowerShell takes what follows a closing quote for an argument of its own."""
    if kind_of(ROOT) != "clone":
        return f"{starter(ROOT)} {script.removesuffix('.py')}"
    return f"uv run --project {quoted(str(ROOT))} {quoted(str(ROOT / 'scripts' / script))}"


def _accept() -> list[str]:
    return [f"{_start('trust.py')} --kb {quoted(str(kb))}" for kb in kbs_in_checkout(pushed_repository())]


def _copied(kb: Path, folder: str) -> str:
    """What the KB still holds of its originals, as it lies here now. It is only said: it never stops a push."""
    if not (kb / "dumps").is_dir():
        return ""
    try:
        ctx = load_kb_context(str(kb), sources="skip")
        with ctx.codec.look(str(ctx.dump_dir)) as unit:
            rows = unit.everything()
        looked = copied_originals(ctx.fs, rows, ctx.pack, str(ctx.kb_dir), partial(in_same_repository, ctx.kb_dir))
        said = copied_said(folder, passages_in_files(rows.table("chunk"), ctx.cfg.codec), looked,
                           f"{_start('migrate.py')} --format --kb {quoted(str(kb))}", f"{_start('check.py')} --kb {quoted(str(kb))}")
    except Exception as exc:  # noqa: BLE001
        said = (f"Gungye Wiki: {folder}/ 에 옮겨 적은 글이 있는지 세지 못했습니다. / "
                f"could not count the copied text of {folder}/: {shown(exc, 200)}")
    return mask_values(said)


def _full_for_ref(top: Path, commit: str, folder: str) -> str | None:
    from gungye_wiki.adapters.codec.compression import write_text_atomically
    from gungye_wiki.adapters.codec.light_check import STAMP, stamp_text
    from gungye_wiki.adapters.program import version_in
    from gungye_wiki.adapters.vcs.auto_pull import _validate_in_temp_worktree
    from scripts.check import main as check

    kb = top / folder

    def validate(tmp: Path) -> str | None:
        if check(["--as-merged", "--stamp", "--kb", str(tmp)]):
            return f"full check failed for {folder or '.'}"
        stamp = (tmp / STAMP).read_text(encoding="utf-8")
        if (kb / "kb.toml").is_file() and stamp == stamp_text(kb, version_in(ROOT)):
            write_text_atomically(kb / STAMP, stamp)
        return None

    if _checked_out(top, commit, kb / STAMP):
        return None if check(["--as-merged", "--stamp", "--kb", str(kb)]) == 0 else f"full check failed for {folder or '.'}"
    return _validate_in_temp_worktree(top, kb, folder, commit, validate)


def _checked_out(top: Path, commit: str, stamp: Path) -> bool:
    head = run_git(top, ["rev-parse", "HEAD"])
    if head.returncode or head.stdout.decode("ascii").strip() != commit:
        return False
    status = run_git(top, ["status", "--porcelain", "-z", "--untracked-files=all"])
    own_stamp = b"?? " + stamp.relative_to(top).as_posix().encode("utf-8")
    return status.returncode == 0 and all(entry == own_stamp for entry in status.stdout.split(b"\0") if entry)


def _local_push_check(top: Path, lines: Sequence[str], trees: GitPushedTrees) -> str | None:
    objects = {parts[1] for line in lines if len(parts := line.split()) == 4 and parts[1].strip("0")}
    for obj in sorted(objects):
        if not is_commit(obj):
            return "invalid Git object in pre-push input"
        kbs = trees.kbs([obj])
        if not kbs:
            continue
        peeled = run_git(top, ["rev-parse", "--verify", f"{obj}^{{commit}}"], text=True)
        commit = peeled.stdout.strip()
        if peeled.returncode != 0 or not is_commit(commit):
            return "the KB is being pushed as a tree without a commit"
        for folder in sorted({kb.folder for kb in kbs}):
            if problem := _full_for_ref(top, commit, folder):
                return problem
    return None


def _switch_local(kb: Path, enable: bool) -> int:
    from gungye_wiki.adapters.codec.compression import write_text_atomically

    hook = GitPushHook(kb, ROOT)
    if hook.common is None:
        raise ValueError("the knowledge base has no Git repository")
    flag = hook.common / _LOCAL_CHECK
    if enable:
        hook.put()
        if hook.state() != "there":
            print(_foreign(kb), file=sys.stderr)
            return 1
        write_text_atomically(flag, "on\n")
    else:
        flag.unlink(missing_ok=True)
    print(f"ok pre-push full KB check {'on' if enable else 'off'}")
    return 0


def _hook(pushed_to: str) -> int:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")  # names of branches
    lines, top, answers = sys.stdin.read().splitlines(), pushed_repository(), AnswersOfThisUser()
    common, trees = shared_git_folder(top), GitPushedTrees(top)
    repository = str(common or "")
    if common is not None and (common / _LOCAL_CHECK).is_file():
        if problem := _local_push_check(top, lines, trees):
            print(f"FAIL push check: {mask_values(problem)}", file=sys.stderr)
            return STOP

    def kbs() -> dict[str, str]:
        try:
            pushed = by_id(pushed_kbs(lines, trees))
        except NotSeen:
            pushed = {}
        return pushed | by_id(kbs_here(top))

    if off := switched_off(repository, kbs, answers):  # by a line in someone else's hook, or for the whole computer
        if off == "this" and (later := came_later(repository, kbs(), answers)):
            print(_also_off(later, f"{_start('push_check.py')} --on --kb {quoted(str(top / later[0]))}"), file=sys.stderr)
        return 0
    judged = judge_push(lines, pushed_to, trees, AnonymousQuestion(), answers, _commands, _accept, windows_paths())
    if judged.said:
        print(judged.said, file=sys.stderr)
    for folder in judged.folders:
        if (top / folder / "kb.toml").is_file() and (said := _copied(top / folder, folder)):
            print(said, file=sys.stderr)
    return STOP if judged.stop else 0


def _switch(off: bool, kb_dir: Path | None) -> int:
    """`kb_dir` None = every KB on this computer."""
    answers = AnswersOfThisUser()
    hook = GitPushHook(kb_dir, ROOT) if kb_dir else None
    if hook and not hook.repository:
        print(f"FAIL push_check {kb_dir} lies in no git repository", file=sys.stderr)
        return 1
    if hook and not off and answers.is_off():
        print(as_commands_for(ROOT, "FAIL push_check it is off for every knowledge base on this computer; first: uv run scripts/push_check.py --on --all"), file=sys.stderr)
        return 1
    where = f"every knowledge base on this computer ({answers_file()})" if hook is None else f"the repository {hook.repository}"
    before = bool(switched_off(hook.repository, hook.kbs, answers)) if hook else answers.is_off()
    if off != before:
        answer = agrees(
            f"{where}\n공개 저장소로 올리는 것을 막는 확인을 끕니까? 이 컴퓨터의 나에게만 꺼지고, 다른 팀원에게는 그대로입니다.\n"
            "Switch off the check that stops a push to a public repository? Only for you on this computer; it stays on for others."
            if off else f"{where}\n꺼 둔 확인을 다시 켭니까?\nSwitch the check on again?"
        )
        if not answer:
            return _not_agreed(answer)
        answers.set_off(off, hook.repository if hook else "", hook.kbs() if hook else ())
    if off:
        if hook and hook.common and not (hook.common / _LOCAL_CHECK).is_file():
            hook.take_out()
        print(f"ok push_check is off for {where}; to switch it on: {_line('--on', kb_dir) if kb_dir else as_commands_for(ROOT, 'uv run scripts/push_check.py --on --all')}")
        return 0
    if kb_dir and hook and keep_hook(hook, answers) == "foreign":
        print(_foreign(kb_dir), file=sys.stderr)
        return 1
    rest = "" if hook else "; a repository that was switched off by itself stays off"
    print(f"ok push_check is on for {where}{rest}")
    return 0


def _status(kb_dir: Path | None) -> int:
    answers, file = AnswersOfThisUser(), answers_file()
    if kb_dir is None:
        print(f"{'off' if answers.is_off() else 'on'} for this computer: {f'a person switched it off ({file})' if answers.is_off() else 'the default'}")
        return 0
    hook = GitPushHook(kb_dir, ROOT)
    if not hook.repository:
        print(f"nothing to check: {kb_dir} lies in no git repository")
    elif off := switched_off(hook.repository, hook.kbs, answers):
        whom = "every knowledge base on this computer" if off == "all" else f"the repository {hook.repository}"
        print(f"off for {kb_dir}: a person switched it off for {whom} ({file}); others who use this knowledge base are not concerned")
    elif read_identity(kb_dir).visibility == PUBLIC:
        print(f"on for {kb_dir}, but it lets this knowledge base pass: its kb.toml declares it public")
    else:
        print({
            "there": f"on for {kb_dir}: a push to a public repository stops, and also when nobody can find out",
            "legacy": _migrate_hook(kb_dir),
            "companion": _missing_companion(kb_dir),
            "missing": f"NOT IN PLACE for {kb_dir}: the hook is missing; run {_line('--on', kb_dir)}",
            "foreign": f"NOT IN PLACE for {kb_dir}: another pre-push hook or hook folder is there and does not start the check; "
                       f"{_line('--on', kb_dir)} shows the line to add",
        }[hook.state()])
    if hook.repository and (said := _copied(kb_dir, kb_dir.name)):
        print(said)
    return 0


def _not_agreed(answer: bool | None) -> int:
    why = "it was not agreed to" if answer is False else "only a person can say so, in a terminal"
    print(f"FAIL push_check {why}; nothing was changed", file=sys.stderr)
    return ONLY_A_PERSON


def _not_public(given: str) -> int:
    address = address_of(given, windows_paths())
    if address is None:
        print("FAIL push_check this is a folder on this computer, which is not asked about", file=sys.stderr)
        return 1
    answer = agrees(
        f"{address.shown}\n허락받은 사람만 읽을 수 있는 저장소가 확실합니까? 공개 저장소로 확인되면 그래도 멈춥니다.\n"
        "Are you sure that only people who were let in can read this repository? A push still stops when it turns out to be public."
    )
    if not answer:
        return _not_agreed(answer)
    AnswersOfThisUser().say_not_public(address.shown)
    print(f"ok push_check when nobody can find out about {address.shown}, a push goes on from now on")
    return 0


@plain_output()
def main(argv: list[str] | None = None) -> int:
    # Without short forms: the guard hook knows the options by their names.
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--status", action="store_true", help="whether the check holds, and why")
    what.add_argument("--off", action="store_true", help="switch the check off, for you on this computer")
    what.add_argument("--on", action="store_true", help="switch it on again, or put the hook in where it is missing")
    what.add_argument("--not-public", metavar="ADDRESS", help="answer for one repository")
    what.add_argument("--local-check-on", action="store_true", help="run a full KB check before each push from this repository")
    what.add_argument("--local-check-off", action="store_true", help="disable the full KB check before pushing from this repository")
    what.add_argument("--hook", nargs=2, metavar=("REMOTE", "ADDRESS"), help="git's own call")
    add_kb_option(parser, required=False, reads=True)
    parser.add_argument("--all", action="store_true", help="with --status, --off, --on: every KB on this computer")
    args = parser.parse_args(argv)
    try:
        if args.hook:
            try:
                return _hook(args.hook[1])
            except Exception as exc:  # noqa: BLE001 - what nobody could look at does not go up
                address = address_of(args.hook[1], windows_paths()) or Address("?")
                print(unseen_text(address, f"{type(exc).__name__}: {exc}", [], ""), file=sys.stderr)
                return STOP
        if args.not_public is not None:
            return _not_public(args.not_public)
        kb_dir = None if args.all else Path(args.kb).resolve()
        if kb_dir and not (kb_dir / "kb.toml").is_file():
            print(f"FAIL push_check {kb_dir} is no knowledge base", file=sys.stderr)
            return 1
        if args.local_check_on or args.local_check_off:
            if kb_dir is None:
                parser.error("the local check is set for one repository")
            return _switch_local(kb_dir, args.local_check_on)
        return _status(kb_dir) if args.status else _switch(args.off, kb_dir)
    except _PROBLEMS as exc:
        print(f"FAIL push_check {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
