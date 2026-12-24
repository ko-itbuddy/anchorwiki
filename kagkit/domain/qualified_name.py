"""Names inside a file: `Outer.of(String,java.sql.Date).inner`. A Java method carries the types of its parameters.

Whoever cuts a name uses these functions: a dot or a bracket inside the types is no border."""

from __future__ import annotations

from collections.abc import Iterable


def parts(name: str) -> list[str]:
    """`A.of(java.sql.Date).b` -> `A`, `of(java.sql.Date)`, `b`."""
    found, start, depth = [], 0, 0
    for at, letter in enumerate(name):
        if letter == "(":
            depth += 1
        elif letter == ")":
            depth -= 1
        elif letter == "." and not depth:
            found.append(name[start:at])
            start = at + 1
    return [*found, name[start:]]


def without_types(name: str) -> str:
    """`A.of(int).b` -> `A.b`-like names as a person says them: `A.of.b`."""
    return ".".join(part.partition("(")[0] or part for part in parts(name))


def types_of(name: str) -> str | None:
    """What stands behind the last name, with its brackets; None: nothing does."""
    last = parts(name)[-1]
    plain, bracket, rest = last.partition("(")
    return bracket + rest if bracket and plain else None


def around(name: str) -> str:
    """The name without its last part: the class of a method. "" at the top of a file."""
    return ".".join(parts(name)[:-1])


def last(name: str) -> str:
    """The last name alone, as a call writes it: `of`."""
    return without_types(parts(name)[-1])


def inside_file(node_id: str) -> tuple[str, str]:
    """(what stands before `::`, the name behind it). A path may hold brackets, so only what is behind is a name."""
    head, _, name = node_id.partition("::")
    return head, name


def id_without_types(node_id: str) -> str:
    head, name = inside_file(node_id)
    return f"{head}::{without_types(name)}" if name else node_id


def meant(given: str, known: Iterable[str]) -> list[str]:
    """The ids that a person can mean by `given`: this very one, else those that are the same without types."""
    known = list(known)
    if given in known:
        return [given]
    if types_of(inside_file(given)[1]) is not None:
        return []
    return sorted(k for k in known if id_without_types(k) == given)
