"""The types of the parameters of a Java method, as they stand in its name: from the text of its file alone.

No language server, no import and no other method is asked, so every computer finds the same name. Java itself refuses two methods in
one class that would be the same after this."""

from __future__ import annotations

import hashlib
from collections import Counter

from gungye_wiki.adapters.route_map.syntax import Node, field, named, text

LONGEST = 80  # letters between the brackets
_PARAMETERS = ("formal_parameter", "spread_parameter")


def _bounds(node: Node | None) -> dict[str, str]:
    """`<T extends Coin & Other, U>` -> T: Coin, U: Object."""
    found: dict[str, str] = {}
    for one in named(node) if node is not None else []:
        if one.type != "type_parameter":
            continue
        name = next((text(n) for n in named(one) if n.type in ("type_identifier", "identifier")), "")
        bound = next((n for n in named(one) if n.type == "type_bound"), None)
        found[name] = _written(named(bound)[0]) if bound is not None and named(bound) else "Object"
    return found


def _written(node: Node) -> str:
    """The type without what stands in `<…>` and without annotations: `java.util.List`, `int[]`."""
    if node.type == "generic_type":
        return _written(named(node)[0])
    if node.type == "annotated_type":
        return _written(named(node)[-1])
    if node.type == "array_type":
        element, dimensions = field(node, "element"), field(node, "dimensions")
        return _written(element or named(node)[0]) + "[]" * (text(dimensions).count("[") if dimensions is not None else 1)
    if node.type == "scoped_type_identifier":
        kept = [_written(n) for n in named(node) if n.type in ("type_identifier", "scoped_type_identifier", "generic_type")]
        return ".".join(kept)
    return "".join(text(node).split())


def _one(node: Node, variables: dict[str, str]) -> tuple[str, str]:
    """(the type in full, the same as short as it can be)."""
    kinds = [n for n in named(node) if n.type not in ("modifiers", "variable_declarator", "identifier", "dimensions", "marker_annotation", "annotation")]
    written = _written(field(node, "type") or kinds[0]) if kinds or field(node, "type") is not None else "?"
    more = field(node, "dimensions")
    arrays = (text(more).count("[") if more is not None else 0) + (node.type == "spread_parameter")
    base, _, own = written.partition("[")
    full = variables.get(base, base) + (f"[{own}" if own else "") + "[]" * arrays
    head, bracket, rest = full.partition("[")
    return full, head.rpartition(".")[2] + bracket + rest


def java_types(node: Node) -> str:
    """`(String,int[])` for a method or a constructor; "" when it has no list of parameters."""
    holder, variables = node, _bounds(field(node, "type_parameters"))
    above = node.parent
    while above is not None:
        if above.type.endswith("_declaration"):
            variables = {**_bounds(field(above, "type_parameters")), **variables}
            if node.type == "compact_constructor_declaration" and holder is node:
                holder = above  # `record Price(int cents) { Price { … } }`: the parameters stand at the record
        above = above.parent
    listed = field(holder, "parameters")
    if listed is None:
        return ""
    both = [_one(p, variables) for p in named(listed) if p.type in _PARAMETERS]
    # A short name that stands for two types here is written in full.
    meant = Counter(short for _, short in {*both})
    names = [full if meant[short] > 1 else short for full, short in both]
    joined = ",".join(names)
    if len(joined) <= LONGEST:
        return f"({joined})"
    kept: list[str] = []
    while len(",".join([*kept, names[len(kept)]])) <= LONGEST - 14:
        kept.append(names[len(kept)])
    digest = hashlib.sha256(",".join(full for full, _ in both).encode("utf-8")).hexdigest()[:8]
    return f"({','.join([*kept, f'+{len(names) - len(kept)}~{digest}'])})"
