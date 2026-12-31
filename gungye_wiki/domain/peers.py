"""Who a KB is, and which KBs the user of this machine has listed."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from gungye_wiki.domain.signs import is_hex

PRIVATE = "private"
PUBLIC = "public"
VISIBILITIES = (PRIVATE, PUBLIC)

_IN_A_NAME = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")


def _is_name(value: str) -> bool:
    return 0 < len(value) <= 40 and _IN_A_NAME.issuperset(value) and value.strip("-") == value


_RULES: dict[str, tuple[Callable[[str], bool], str]] = {
    "id": (lambda value: is_hex(value, 32), "32 characters 0-9 a-f, written by the program"),
    "name": (_is_name, "at most 40 characters a-z, 0-9 and -, not - at an end"),
    "visibility": (VISIBILITIES.__contains__, " or ".join(VISIBILITIES)),
}


@dataclass(frozen=True)
class Identity:
    """What a KB says about itself in the table `[kb]` of its kb.toml. "" = not stated."""

    id: str = ""
    name: str = ""
    visibility: str = ""


@dataclass(frozen=True)
class ListedKB:
    """One KB in the user's own list."""

    name: str
    path: str
    id: str
    trust: bool = False
    split_from: str = ""  # the folder of the wiki that its items were chosen from; it stands in this list alone, never in the new wiki


def problem_with(key: str, value: object) -> str:
    """Why `value` cannot stand for `key` in `[kb]`, or ""."""
    rule, wanted = _RULES[key]
    return "" if isinstance(value, str) and rule(value) else f"{key} must be {wanted}"


def identity_problems(table: object) -> list[str]:
    if table is None:
        return []
    if not isinstance(table, Mapping):
        return ["[kb] is not a table"]
    return [f"[kb] {said}" for key in _RULES if key in table and (said := problem_with(key, table[key]))]


def identity_of(table: Any) -> Identity:
    """A table with a mistake states nothing, so the stricter rules hold until it is repaired."""
    if table is None or identity_problems(table):
        return Identity()
    return Identity(**{key: table.get(key, "") for key in _RULES})
