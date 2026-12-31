"""Which code draws which stored screen or component: only pairs that somebody stated in the code.

An equal name, an equal text or a ticket that names both is no statement and gives no pair here.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from gungye_wiki.domain.code_map import CodePlace
from gungye_wiki.domain.design_unit import parse_figma_url
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.writer_rules import attrs_of

DRAWS = "draws"
VIEW = "view"  # the role of screens and components in the catalogue of relations

NO_COMPONENT = "the statement names no component"
NOT_WRITTEN_OUT = "the address is not written out in the statement"
NOT_FIGMA = "the address is not one of a Figma file"
A_BRANCH = "the address leads to a branch of the Figma file"
NO_NODE = "the address names no screen or component of the file"
NOT_STORED = "stated, but this design is not stored here"
STORED_TWICE = "this design is stored more than once"

Address = tuple[str, str]  # Figma file and the node in it


@dataclass(frozen=True)
class Statement:
    """One place in the code that says: this component is that design."""

    source: str
    path: str
    line: int
    line_end: int
    name: str  # the component as it is written; "" when none is named
    address: Address | None
    component: CodePlace | None
    reason: str = ""  # why it gives no pair

    @property
    def place(self) -> str:
        return f"{self.source}:{self.path}:{self.line}"


def address_of(url: str) -> tuple[Address | None, str]:
    """(file and node, "") or (None, why not)."""
    try:
        found = parse_figma_url(url)
    except ValueError:
        return None, NOT_FIGMA
    if "/branch/" in url.partition("?")[0]:
        return None, A_BRANCH
    if not found["has_node_id"]:
        return None, NO_NODE
    return (str(found["file_key"]), str(found["node_id"])), ""


def stored_views(rows: Rows, pack: Pack) -> dict[Address, list[str]]:
    """Address -> the ids of the screens and components stored from it."""
    kinds = {name for name, spec in pack.node_types.items() if spec.part == VIEW}
    found: dict[Address, list[str]] = {}
    for node in rows.table("node"):
        if node["type"] in kinds:
            attrs = attrs_of(node)
            if attrs.get("file_key") and attrs.get("node_id"):
                found.setdefault((str(attrs["file_key"]), str(attrs["node_id"])), []).append(str(node["id"]))
    return found


def pairs(
    statements: Iterable[Statement], views: dict[Address, list[str]]
) -> tuple[dict[tuple[str, str], list[Statement]], list[tuple[Statement, str]]]:
    """((component, view) -> everything that states it, [(statement without a pair, why)])."""
    stated: dict[tuple[str, str], list[Statement]] = {}
    left: list[tuple[Statement, str]] = []
    for one in statements:
        there = views.get(one.address, []) if one.address else []
        if one.component is None or one.address is None:
            left.append((one, one.reason))
        elif len(there) != 1:
            left.append((one, STORED_TWICE if there else NOT_STORED))
        else:
            stated.setdefault((one.component.node_id, there[0]), []).append(one)
    return stated, left
