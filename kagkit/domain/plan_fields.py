"""Fields and values in a plan: what cannot be compared fails with a reason, it is not left out in silence."""

from __future__ import annotations

import json
import operator
from collections.abc import Callable, Iterable, Mapping
from typing import Any

_ORDER: dict[str, Callable[[Any, Any], bool]] = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}
_ORDERED = ("a text", "a number", "true or false")
Value = Callable[[dict[str, Any], str], Any]


class PlanError(ValueError):
    """A step that cannot be carried out as it was written."""


def _blob(row: Mapping[str, Any], column: str) -> dict[str, Any]:
    try:
        held = json.loads(row.get(column) or "{}")
    except ValueError:
        return {}
    return held if isinstance(held, dict) else {}


def fields_of(row: Mapping[str, Any]) -> dict[str, Any]:
    """The columns of a row, then its attributes or, without any, what its place and anchor say."""
    inside = [_blob(row, "attrs_json")] if "attrs_json" in row else [_blob(row, "locator_json"), _blob(row, "anchor_json")]
    out = dict(row)
    for held in inside:
        for name, value in held.items():
            out.setdefault(name, value)
    return out


def kind(value: Any) -> str:
    if value is None:
        return "nothing"
    if isinstance(value, bool):
        return "true or false"
    if isinstance(value, (int, float)):
        return "a number"
    if isinstance(value, str):
        return "a text"
    return "a list" if isinstance(value, (list, tuple)) else "an object"


def argument(op: str, out: str, args: Mapping[str, Any], name: str) -> Any:
    if name not in args:
        raise PlanError(f"{op} {out!r} needs `{name}`")
    return args[name]


def check_field(where: str, items: Iterable[dict[str, Any]], name: str, value: Value) -> None:
    """Without a row in hand there is nothing to say about its fields."""
    there: set[str] = set()
    for row in items:
        held = fields_of(row)
        if name in held or value(row, name) is not None:
            return
        there |= {k for k, v in held.items() if not k.endswith("_json") and kind(v) not in ("a list", "an object")}
    if there:
        raise PlanError(f"{where}: no row in hand has the field {name!r}; fields there are: {', '.join(sorted(there))}")


def matches(where: str, row: Mapping[str, Any], name: str, held: Any, op: str, wanted: Any) -> bool:
    """A row without a value matches nothing but `== null` and `!= <value>`."""
    if op == "contains":
        return held is not None and str(wanted).lower() in str(held).lower()
    if op not in ("==", "=", "!=", *_ORDER):
        raise PlanError(f"{where}: unknown comparison {op!r}; there are ==, !=, <, <=, >, >=, contains")
    if op in _ORDER and kind(wanted) not in _ORDERED:
        raise PlanError(f"{where}: {op} needs a text or a number for the field {name!r}, and the plan gives {kind(wanted)}")
    if held is not None and wanted is not None and kind(held) != kind(wanted):
        one = row.get("id") or row.get("chunk_id") or "a row"
        raise PlanError(f"{where}: unlike values for the field {name!r}: {one} holds {kind(held)} and the plan gives {kind(wanted)}")
    if op in _ORDER:
        return held is not None and _ORDER[op](held, wanted)
    return (held == wanted) != (op == "!=")


def in_order_of(where: str, items: list[dict[str, Any]], name: str, value: Value, desc: bool) -> list[dict[str, Any]]:
    kinds = sorted({kind(v) for r in items if (v := value(r, name)) is not None})
    if len(kinds) > 1 or not set(kinds) <= set(_ORDERED):
        raise PlanError(f"{where}: the values of the field {name!r} cannot be put in order: the rows hold {' and '.join(kinds)}")
    empty = "" if kinds == ["a text"] else 0
    return sorted(items, key=lambda r: ((v := value(r, name)) is None, empty if v is None else v), reverse=desc)
