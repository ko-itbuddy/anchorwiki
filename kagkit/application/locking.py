"""Hold the dump lock for the whole read-modify-write of a write use case."""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any, TypeVar

F = TypeVar("F", bound=Callable[..., Any])


def locks_dumps(use_case: F) -> F:
    code = use_case.__code__
    positional = code.co_varnames[: code.co_argcount]

    @functools.wraps(use_case)
    def run(*args: Any, **kwargs: Any) -> Any:
        bound = {**dict(zip(positional, args)), **kwargs}
        with bound["codec"].locked(bound["dump_dir"]):
            return use_case(*args, **kwargs)

    return run  # type: ignore[return-value]
