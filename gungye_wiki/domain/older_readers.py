"""What an older reader refuses. A shared wiki gets no such row before its administrator says that every reader is updated."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from gungye_wiki.domain.model import Rows

READS_FROM = "0.10.0"
OPTION = "--readers-updated"

# By pack of the program, what a reader before READS_FROM does not have. A pack not named here is new to it, or is the KB's own.
NEWER_NODE_TYPES = {
    "code-repo": frozenset({
        "deployment", "environment", "external_system", "idea", "incident", "infra_resource", "job", "measurement",
        "procedure", "topic", "trigger"}),
    "policy-docs": frozenset({"idea", "incident", "infra_resource", "measurement"}),
    "work-log": frozenset({"skill", "workflow_step"}),
}
# Packs of the program that such a reader does not have: it cannot open a wiki that lists one.
NEWER_PACKS = frozenset({"marketing", "roblox-project", "unity-project"})
NEWER_SOURCE_KINDS = {"code-repo": frozenset({"media"}), "policy-docs": frozenset({"media"})}
# Relations that such a reader does not take between types it has, as (relation, type it starts at; "" for any).
# Every other new relation starts or ends at a new type.
NEWER_EDGES = {"code-repo": frozenset({("joined", ""), ("guards", ""), ("requests", "class")})}


@dataclass(frozen=True)
class Newer:
    node_types: frozenset[str]
    source_kinds: frozenset[str]
    edges: frozenset[tuple[str, str]]

    @classmethod
    def of(cls, packs: Sequence[str]) -> Newer:
        def joined(table: dict[str, frozenset]) -> frozenset:
            return frozenset().union(*(table.get(pack, ()) for pack in packs))

        return cls(joined(NEWER_NODE_TYPES), joined(NEWER_SOURCE_KINDS), joined(NEWER_EDGES))

    def found_in(self, rows: Rows) -> list[str]:
        """The names in these rows that an older reader does not know."""
        types = {node["id"]: node["type"] for node in rows.table("node")}
        found = {kind for kind in types.values() if kind in self.node_types}
        found |= {row["kind"] for row in rows.table("source") if row["kind"] in self.source_kinds}
        found |= {edge["rel"] for edge in rows.table("edge")
                  if (edge["rel"], "") in self.edges or (edge["rel"], types.get(edge["src"], "")) in self.edges}
        return sorted(found)


class OlderReadersWouldBreak(SystemExit):
    """Ends the command. No Exception, so that no step takes it for the fault of one source and goes on."""

    def __init__(self, names: Sequence[str]) -> None:
        super().__init__(
            f"FAIL versions before {READS_FROM} could no longer read this shared wiki: this write adds {', '.join(map(repr, names))}. "
            f"It was not stored. Ask the person who runs the wiki first: every computer and automation that reads it "
            f"needs {READS_FROM} or later. Then run the same command again with {OPTION}.")


@dataclass(frozen=True)
class OlderReaders:
    """`shared`: whether others can have a copy of the wiki; asked only when it matters."""

    newer: Newer
    shared: Callable[[], bool]

    def keep_out(self, rows: Rows, stored_already: Callable[[Newer], bool]) -> None:
        """`rows` as a write would leave them. A wiki that holds such a row already has no older reader left to protect."""
        if (names := self.newer.found_in(rows)) and not stored_already(self.newer) and self.shared():
            raise OlderReadersWouldBreak(names)

    def keep_out_pack(self, pack: str, rows: Callable[[], Rows]) -> None:
        """Before `pack`, one of the program's, is added to a wiki that has `rows`."""
        if pack in NEWER_PACKS and not self.newer.found_in(rows()) and self.shared():
            raise OlderReadersWouldBreak([pack])
