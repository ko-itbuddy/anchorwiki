"""Git facts read once per command, held in memory only.

Outside `command_scope()` nothing is remembered. The scope ends with the command, and
every fetch drops what was read before it, so no answer outlives the refs it was read from.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, TypeVar

T = TypeVar("T")

_FACTS: ContextVar[dict[Hashable, Any] | None] = ContextVar("kag_git_facts", default=None)
_UNREAD: Any = object()


@contextmanager
def command_scope() -> Iterator[None]:
    if _FACTS.get() is not None:
        yield
        return
    token = _FACTS.set({})
    try:
        yield
    finally:
        _FACTS.reset(token)


def once(key: Hashable, read: Callable[[], T]) -> T:
    """Return `read()`, calling it only the first time `key` is asked for in this command."""
    facts = _FACTS.get()
    if facts is None:
        return read()
    value = facts.get(key, _UNREAD)
    if value is _UNREAD:
        value = facts[key] = read()
    return value  # not looked up again: another thread may have called `forget` since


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


_KEEP_ON_REF_MOVE = frozenset({"git-trust", "git-where", "git-look", "git-own-settings"})


def forget() -> None:
    """Drop everything read so far; call after anything that moves refs."""
    facts = _FACTS.get()
    if facts is not None:
        facts.clear()


def forget_refs() -> None:
    """Drop ref and worktree answers while keeping verified repository trust facts for this command."""
    facts = _FACTS.get()
    if facts is not None:
        for key in [k for k in facts if not (isinstance(k, tuple) and k and k[0] in _KEEP_ON_REF_MOVE)]:
            del facts[key]
