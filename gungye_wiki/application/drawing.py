"""The rows of a KB while they are drawn from its originals (no writing to disk)."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.domain.chunking import RawChunk
from gungye_wiki.domain.model import Anchor, Locator, Rows, Source
from gungye_wiki.domain.not_seen import why_unreadable
from gungye_wiki.domain.row_hash import row_key_for_row
from gungye_wiki.ports.protocols import VersionControl


SUMMARY = 200  # characters of a summary that is cut from an original


def first_line(lines: Iterable[str], otherwise: str) -> str:
    """The first line that says something."""
    return next((line.strip() for line in lines if line.strip()), otherwise)


@dataclass(frozen=True)
class Cited:
    """The place in an original that a row is drawn from."""

    source: Source
    locator: Locator
    anchor: Anchor


@dataclass
class Drawing:
    rows: Rows
    passages: Collection[str]  # the ids of the texts that are stored
    files: int = 0  # originals that gave something
    nodes: int = 0
    edges: int = 0
    unread: list[tuple[str, str, str]] = field(default_factory=list)  # source, file and why it cannot be read

    def text_of(self, vcs: VersionControl, src: Source, file: str) -> str | None:
        """None for a file that cannot be read; it is named in `unread`."""
        try:
            return vcs.show(src, "", file)
        except (OSError, RuntimeError, ValueError) as exc:
            self.unread.append((src.name, file, why_unreadable(exc)))
            return None

    def has_text(self, cut: Iterable[RawChunk], source: str, file: str) -> bool:
        """Whether the passages that rows of this file link to are stored; else the file goes to `unread` with what to run."""
        if all(chunk.chunk_id in self.passages for chunk in cut):
            return True
        self.unread.append((source, file, "its text is not stored yet, run ingest.py first and then extract.py again"))
        return False

    def node(self, row: dict[str, Any], cited: Cited) -> None:
        self._draw("node", row, cited)
        self.nodes += 1

    def edge(self, src: str, rel: str, dst: str, cited: Cited) -> None:
        self._draw("edge", {"src": src, "rel": rel, "dst": dst}, cited)
        self.edges += 1

    def link(self, chunk_id: str, node_id: str) -> None:
        self.rows.upsert("chunk_node", {"chunk_id": chunk_id, "node_id": node_id, "origin": "extract", "confidence": "heuristic"})

    def _draw(self, table: str, row: dict[str, Any], cited: Cited) -> None:
        """A row that the tool read, with the place it stands on.

        A row that a hand wrote stays, and so does its evidence: with the new hash, a sentence about the old
        original would look as if it told of the new one.
        """
        key = row_key_for_row(table, row)
        stored = self.rows.get(table, tuple(key.split(":", 1)[1].split("|")))
        if stored is not None and stored["origin"] != "extract":
            return
        self.rows.upsert(table, {**row, "origin": "extract", "confidence": stored["confidence"] if stored else "heuristic"})
        self.rows.upsert("evidence", {
            "row_key": key, "seq": 1, "kind": cited.source.kind, "source": cited.source.name,
            "locator_json": cited.locator.to_json(), "anchor_json": cited.anchor.to_json()})
