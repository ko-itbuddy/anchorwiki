"""Where a command spends its time: `with step("git"): ...` around a piece of work.

Nobody listens as a rule, and then a step costs one look at a variable. Whoever listens measures: `adapters/debug_log.py`.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any, Protocol, TypeVar

F = TypeVar("F", bound=Callable[..., Any])


class Block(Protocol):
    def __enter__(self) -> Any: ...
    def __exit__(self, *failed: Any) -> bool | None: ...


class Listener(Protocol):
    """The names of steps and counts stand in the code, never in the data."""

    counts: dict[str, int]
    where: str  # the folder of the knowledge base; whoever writes it down makes a number of it

    def of(self, name: str) -> Block: ...


class _Nothing:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *failed: Any) -> None:
        return None


_NOTHING = _Nothing()
_listening: Listener | None = None


def listen(steps: Listener | None) -> None:
    global _listening
    _listening = steps


def step(name: str) -> Block:
    return _NOTHING if _listening is None else _listening.of(name)


def in_step(name: str) -> Callable[[F], F]:
    """The whole function is one step."""
    def decorate(work: F) -> F:
        @functools.wraps(work)
        def run(*args: Any, **kwargs: Any) -> Any:
            with step(name):
                return work(*args, **kwargs)
        return run  # type: ignore[return-value]
    return decorate


def listening() -> bool:
    return _listening is not None


def count(name: str, number: int) -> None:
    """A number that tells how much there was to do."""
    if _listening is not None:
        _listening.counts[name] = number


def works_on(folder: str) -> None:
    if _listening is not None:
        _listening.where = folder
