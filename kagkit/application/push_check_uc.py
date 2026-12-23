"""The check before a push, and keeping its hook in place."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from kagkit.domain.publicity import (
    NOT_PUBLIC,
    PUBLIC,
    UNKNOWN_STOPS,
    Address,
    Commands,
    Seen,
    address_of,
    is_declared,
    stop_text,
    unseen_text,
    verdict,
)
from kagkit.ports.push_check import NotSeen, Publicity, PushAnswers, PushedTrees, PushHook


@dataclass(frozen=True)
class Judged:
    stop: bool = False
    said: str = ""


def _look(address: Address, publicity: Publicity) -> tuple[str, Seen]:
    seen = publicity.ask(address.ask) if address.ask else Seen(trouble="an address of this form cannot be asked about")
    return verdict(seen, address.guessed), seen


def judge_push(
    lines: Iterable[str], pushed_to: str, trees: PushedTrees, publicity: Publicity, answers: PushAnswers,
    commands: Callable[[Sequence[str], Address], Commands], accept: Callable[[], Sequence[str]], windows: bool = False,
) -> Judged:
    """`lines`: what git tells a pre-push hook, `<local ref> <local id> <remote ref> <remote id>` each."""
    address = address_of(pushed_to, windows)
    if address is None:
        return Judged()
    commits = dict.fromkeys(parts[1] for line in lines if len(parts := line.split()) == 4)
    try:
        kbs = trees.kbs([commit for commit in commits if commit.strip("0")])  # only zeros: a branch is deleted there
    except NotSeen as exc:
        return Judged(UNKNOWN_STOPS, unseen_text(address, str(exc), accept() if exc.line else [], exc.line))
    folders = dict.fromkeys(kb.folder for kb in kbs if not is_declared(kb.config))
    if not folders:
        return Judged()  # nothing was sent anywhere
    found, seen = _look(address, publicity)
    if found == NOT_PUBLIC:
        return Judged()
    if found == PUBLIC or UNKNOWN_STOPS and not answers.is_not_public(address.shown):
        return Judged(True, stop_text(address, list(folders), found, seen, commands(list(folders), address)))
    return Judged(said=(
        f"AnchorWiki: {address.shown} 가 공개 저장소인지 알아내지 못했습니다({seen}). push는 그대로 진행합니다.\n"
        f"AnchorWiki: could not find out whether {address.shown} is a public repository ({seen}); the push goes on."
    ))


def switched_off(repository: str, answers: PushAnswers) -> str:
    """`all`, `this`, or "" when the check holds."""
    if answers.is_off():
        return "all"
    return "this" if repository and answers.is_off(repository) else ""


def keep_hook(hook: PushHook, answers: PushAnswers) -> str:
    """Put the hook in where it is missing. What was done: "" (nothing to say), `put`, `foreign` or `off`."""
    if not hook.repository:
        return ""
    if switched_off(hook.repository, answers):
        return "off"
    state = hook.state()
    hook.put()  # also when it is there: this program may have moved
    return {"missing": "put", "foreign": "foreign"}.get(state, "")


def public_addresses(hook: PushHook, publicity: Publicity, windows: bool = False) -> list[str]:
    """The addresses `git push` can go to that anyone can read. Says nothing about one that did not answer."""
    addresses = dict.fromkeys(a for pushed_to in hook.push_addresses() if (a := address_of(pushed_to, windows)) and a.ask)
    return [address.shown for address in addresses if _look(address, publicity)[0] == PUBLIC]
