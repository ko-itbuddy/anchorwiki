"""What the body of a request or an answer holds, as far as its declared type says it.

An item is known only when its type and its name in JSON are written in the code. Every other place
is an `OpenBody`, so a body without items is one whose type has none, never one that was not read.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from gungye_wiki.domain.node_id import new_id

FIELD = "field"  # node type of one item
FIELD_UNTYPED = "field-untyped"  # gap reason of an `OpenBody`
REQUEST, RESPONSE = "request", "response"
EACH = "[]"  # in `at`: every member of a list

# What becomes of an empty value at this item. Only an annotation of the framework decides it.
REFUSED = "refused"
LEFT_OUT = "field-left-out"
PASSED_ON = "passed-on"
DIFFERS = "differs"  # null and an item that is not there are treated in two ways, as when only the second gets a default
UNCONFIRMED = "unconfirmed"


@dataclass(frozen=True)
class BodyField:
    """One item: where its type declares it, and where it stands in this body."""

    source: str
    file: str
    line: int
    line_end: int
    symbol: str  # `OrderRequest.receiverName`
    at: tuple[str, ...]  # names in JSON from the top: ("items", EACH, "sku")
    type: str  # as written
    nullable: bool | None  # what the declaration says, None when it says nothing; it keeps nothing out by itself
    if_empty: str = UNCONFIRMED
    named_at: tuple[int, int] | None = field(default=None, compare=False)  # row and byte column of its name, from 0; None: it has no name of its own

    @property
    def name(self) -> str:
        return next((n for n in reversed(self.at) if n != EACH), "")

    def node_id(self, side: str) -> str:
        """One node for each declaration and side, however many bodies hold it."""
        return new_id(FIELD, self.source, self.file, f"{self.symbol} {side}")

    def attrs(self, side: str) -> dict[str, object]:
        """The fields that the pack has for the node."""
        known = {} if self.nullable is None else {"nullable": self.nullable}
        return {"path": self.file, "symbol": self.symbol, "type": self.type, "name": self.name, "side": side, **known}


@dataclass(frozen=True)
class OpenBody:
    """A part of a body that nothing declares, or whose declaration was not found."""

    file: str
    line: int
    line_end: int
    at: tuple[str, ...]
    detail: str  # a name or a reason; never a source line


@dataclass(frozen=True)
class Body:
    side: str
    type: str  # as written; "" when none is
    fields: tuple[BodyField, ...] = ()
    open: tuple[OpenBody, ...] = ()
