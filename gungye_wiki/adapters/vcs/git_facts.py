"""Git facts read once per command, held in memory only.

Outside `command_scope()` nothing is remembered. The scope ends with the command, and
every fetch drops what was read before it, so no answer outlives the refs it was read from.
Only what `while_same` keeps goes on after that, and each use of it reads the proof again.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, TypeVar

T = TypeVar("T")

_FACTS: ContextVar[dict[Hashable, Any] | None] = ContextVar("gungye_wiki_git_facts", default=None)
_PROVEN: ContextVar[dict[Hashable, tuple[Any, Any]] | None] = ContextVar("gungye_wiki_git_facts_proven", default=None)
_UNREAD: Any = object()


@contextmanager
def command_scope() -> Iterator[None]:
    if _FACTS.get() is not None:
        yield
        return
    token, proven = _FACTS.set({}), _PROVEN.set({})
    try:
        yield
    finally:
        _FACTS.reset(token)
        _PROVEN.reset(proven)


def once(key: Hashable, read: Callable[[], T]) -> T:
    """Return `read()`, calling it only the first time `key` is asked for in this command."""
    facts = _FACTS.get()
    if facts is None:
        return read()
    value = facts.get(key, _UNREAD)
    if value is _UNREAD:
        value = facts[key] = read()
    return value  # not looked up again: another thread may have called `forget` since


def while_same(key: Hashable, proof: Callable[[], object | None], read: Callable[[], T], holds: Callable[[T], bool]) -> T:
    """`read()`, or its answer of before when `proof()`, taken now, is what it was before that answer was read.

    Also after `forget`. Nothing is kept without a proof (None), nor an answer that `holds` does not vouch for.
    """
    kept = _PROVEN.get()
    if kept is None:
        return read()
    now, before = proof(), kept.get(key)
    if before is not None and now is not None and before[0] == now:
        return before[1]
    value = read()
    if holds(value) and now is not None:  # it is asked in any case: it may learn what the next proof needs
        kept[key] = now, value
    return value


def active() -> bool:
    return _FACTS.get() is not None


def known(key: Hashable) -> bool:
    facts = _FACTS.get()
    return facts is not None and key in facts


def know(key: Hashable, value: Any) -> None:
    """Put down an answer that was read together with others."""
    facts = _FACTS.get()
    if facts is not None:
        facts.setdefault(key, value)


def forget() -> None:
    """Drop everything read so far; call after anything that moves refs."""
    facts = _FACTS.get()
    if facts is not None:
        facts.clear()
