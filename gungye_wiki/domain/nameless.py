"""The names of functions that have none in the code: a function that is given to a route is called by the statement that registers it.

Its parameters alone do not tell it from the others: most handlers of one service have the same ones. The name holds no line, so it
stays when something is written above. How such a function is called is decided here and nowhere else.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable
from dataclasses import replace

from gungye_wiki.domain.redaction import find_values
from gungye_wiki.domain.route_map import Nameless

_LONGEST = 120  # signs of a name


def name_of(statement: str) -> str:
    """`statement`: the code that registers the function, up to its body. The name is `router.get('/items/:id', async (req, res)`."""
    name = " ".join(statement.split()).removesuffix("=>").rstrip()
    sign = hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]
    if find_values(name):
        return f"function without a name {sign}"
    return name if len(name) <= _LONGEST else f"{name[:_LONGEST - 10].rstrip()}… {sign}"


def numbered(found: Iterable[Nameless]) -> list[Nameless]:
    """One for each function, and a number behind the second and every further one of a name in a file."""
    first: dict[tuple[str, int, int], Nameless] = {}
    for one in sorted(found, key=lambda one: (one.at, not one.named)):
        first.setdefault(one.at, one)
    times: Counter[tuple[str, str]] = Counter()
    out = []
    for one in first.values():
        times[one.file, one.name] += not one.named
        many = times[one.file, one.name]
        out.append(one if one.named or many == 1 else replace(one, name=f"{one.name} ({many})"))
    return out
