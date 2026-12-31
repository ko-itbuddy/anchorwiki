"""Hold the dump lock for the whole read-modify-write of a write use case.

Git knows nothing of this lock. Where a merge or a pull comes in between, the use case is done once more, on the files as they are then.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any, TypeVar

from gungye_wiki.domain.faults import ChangedMeanwhile

F = TypeVar("F", bound=Callable[..., Any])


def locks_dumps(use_case: F) -> F:
    code = use_case.__code__
    positional = code.co_varnames[: code.co_argcount]

    @functools.wraps(use_case)
    def run(*args: Any, **kwargs: Any) -> Any:
        bound = {**dict(zip(positional, args)), **kwargs}
        for last in (False, True):
            with bound["codec"].locked(bound["dump_dir"]) as outermost:
                try:
                    return use_case(*args, **kwargs)
                except ChangedMeanwhile:
                    if last or not outermost:  # who holds the lock around this has read the rows too
                        raise

    return run  # type: ignore[return-value]
