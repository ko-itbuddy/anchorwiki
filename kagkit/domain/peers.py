"""Who a KB is, and which KBs the user of this machine has listed."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

PRIVATE = "private"
PUBLIC = "public"
VISIBILITIES = (PRIVATE, PUBLIC)

_RULES = {
    "id": (re.compile(r"[0-9a-f]{32}"), "32 characters 0-9 a-f, written by the program"),
    "name": (re.compile(r"[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?"), "at most 40 characters a-z, 0-9 and -, not - at an end"),
    "visibility": (re.compile("|".join(VISIBILITIES)), " or ".join(VISIBILITIES)),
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


def problem_with(key: str, value: object) -> str:
    """Why `value` cannot stand for `key` in `[kb]`, or ""."""
    rule, wanted = _RULES[key]
    return "" if isinstance(value, str) and rule.fullmatch(value) else f"{key} must be {wanted}"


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
