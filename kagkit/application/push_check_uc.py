"""The check before a push, and keeping its hook in place."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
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
from kagkit.ports.push_check import NO_ID, NotSeen, Publicity, PushAnswers, PushedKB, PushedTrees, PushHook


@dataclass(frozen=True)
class Judged:
    stop: bool = False
    said: str = ""


def _look(address: Address, publicity: Publicity) -> tuple[str, Seen]:
    seen = publicity.ask(address.ask) if address.ask else Seen(trouble="an address of this form cannot be asked about")
    return verdict(seen, address.guessed), seen


def pushed_kbs(lines: Iterable[str], trees: PushedTrees) -> list[PushedKB]:
    """`lines`: what git tells a pre-push hook, `<local ref> <local id> <remote ref> <remote id>` each."""
    commits = dict.fromkeys(parts[1] for line in lines if len(parts := line.split()) == 4)
    return trees.kbs([commit for commit in commits if commit.strip("0")])  # only zeros: a branch is deleted there


def judge_push(
    lines: Iterable[str], pushed_to: str, trees: PushedTrees, publicity: Publicity, answers: PushAnswers,
    commands: Callable[[Sequence[str], Address], Commands], accept: Callable[[], Sequence[str]], windows: bool = False,
) -> Judged:
    address = address_of(pushed_to, windows)
    if address is None:
        return Judged()
    try:
        kbs = pushed_kbs(lines, trees)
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


def open_to_others(addresses: Iterable[str], publicity: Publicity, answers: PushAnswers, windows: bool = False) -> list[str]:
    """Of the addresses that a push can go to, those not known to keep strangers out, each with what was found."""
    found = []
    for address in dict.fromkeys(a for pushed_to in addresses if (a := address_of(pushed_to, windows))):
        said, seen = _look(address, publicity)
        if said == NOT_PUBLIC or said != PUBLIC and answers.is_not_public(address.shown):
            continue
        found.append(f"{address.shown} ({'it is public' if said == PUBLIC else f'it could not be told whether it is public: {seen}'})")
    return found


def _spoken_of(name: str, said_for: Collection[str]) -> bool:
    return name in said_for or name.startswith(NO_ID) and NO_ID in said_for


def switched_off(repository: str, kbs: Callable[[], Mapping[str, str]], answers: PushAnswers) -> str:
    """`all`, `this`, or "" when the check holds. `this`: at this place still lies a KB that a person switched it off for;
    another repository that came to the same place was never spoken of."""
    if answers.is_off():
        return "all"
    said_for = answers.off_for(repository) if repository else frozenset()
    return "this" if said_for and any(_spoken_of(name, said_for) for name in kbs()) else ""


def came_later(repository: str, kbs: Mapping[str, str], answers: PushAnswers) -> list[str]:
    """The folders of KBs that came into a repository after a person switched it off there. Each is named once."""
    said_for = answers.off_for(repository)
    if new := {name: folder for name, folder in kbs.items() if not _spoken_of(name, said_for)}:
        answers.set_off(True, repository, {*said_for, *new})
    return sorted(new.values())


def keep_hook(hook: PushHook, answers: PushAnswers) -> str:
    """Put the hook in where it is missing. What was done: "" (nothing to say), `put`, `foreign` or `off`."""
    if not hook.repository:
        return ""
    if switched_off(hook.repository, hook.kbs, answers):
        return "off"
    state = hook.state()
    hook.put()  # also when it is there: this program may have moved
    return {"missing": "put", "foreign": "foreign"}.get(state, "")


def public_addresses(hook: PushHook, publicity: Publicity, windows: bool = False) -> list[str]:
    """The addresses `git push` can go to that anyone can read. Says nothing about one that did not answer."""
    addresses = dict.fromkeys(a for pushed_to in hook.push_addresses() if (a := address_of(pushed_to, windows)) and a.ask)
    return [address.shown for address in addresses if _look(address, publicity)[0] == PUBLIC]
