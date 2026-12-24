"""Which files a language server cannot take.

A server reads all files of a project before it answers, so one it cannot take spoils every answer, and the
question that failed does not tell which file it was. Smaller and smaller parts are given to a fresh server until
the files are found.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence

MOST_SECONDS = 120.0  # for one search


class NotFound(Exception):
    """The failure is the server's own, or the search took too long."""


def find_refused(names: Sequence[str], why: Callable[[Sequence[str]], str], most: float = MOST_SECONDS) -> dict[str, str]:
    """File -> why the server failed with it. `why` tries a server with some files: "" when it answers."""
    end = time.monotonic() + most

    def tried(some: Sequence[str]) -> str:
        if time.monotonic() > end:
            raise NotFound
        return why(some)

    if tried(()):
        raise NotFound
    units: dict[str, list[str]] = {}
    for name in sorted(names):  # a component and its template stay together: one is read through the other
        folder, _, last = name.rpartition("/")
        units.setdefault(f"{folder}/{last.rpartition('.')[0]}", []).append(name)

    def among(parts: list[list[str]], known: bool) -> dict[str, str]:
        some = [name for part in parts for name in part]
        reason = "" if known else tried(some)
        if not known and not reason:
            return {}
        if len(parts) == 1:
            return alone(parts[0], reason or tried(some))
        half = len(parts) // 2
        found = among(parts[:half], known=False)
        return found | among(parts[half:], known=not found)  # one of the halves has it

    def alone(names: list[str], reason: str) -> dict[str, str]:
        if not reason:
            raise NotFound  # only together with a file of another part
        if len(names) == 1:
            return {names[0]: reason}
        found = {name: each for name in names if (each := tried((name,)))}
        return found or {name: reason for name in names if name.endswith(".html")} or dict.fromkeys(names, reason)

    return among(list(units.values()), known=False)
