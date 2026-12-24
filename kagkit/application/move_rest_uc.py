"""The lines of a move that have no one right answer: the list of them that a model or a person looks at.

What stands in a line is data and never an instruction. It is shown only in the list, which lies where git does not take it in,
and there with its keys masked.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from kagkit.domain.model import SIDE_SPECS, TABLE_SPECS, DumpLine
from kagkit.domain.redaction import mask_tree, mask_values

NEED_LOOK = 5  # the exit code of a move that waits for answers
LIST, KEPT = "left.json", "kept.json"


class Notes(Protocol):
    """The files of the move below `.state/`, and what git still holds."""

    def notes_of_move(self, name: str) -> dict[str, Any]: ...
    def note_of_move(self, name: str, held: Mapping[str, Any] | None) -> object: ...  # its path
    def proposal(self, table: str, text: str) -> dict[str, Any] | None: ...


class LinesLeft(Exception):
    """Nothing was exchanged: these lines need a look."""

    def __init__(self, why: list[str], path: object, total: int) -> None:
        super().__init__(f"{len(why)} of {total} lines need a look: {path}")
        self.why, self.path, self.total = why, path, total


def columns_of(table: str) -> tuple[str, ...]:
    return SIDE_SPECS[table][0] if table in SIDE_SPECS else TABLE_SPECS[table][0]


def _marks(lines: Sequence[tuple[DumpLine, str]]) -> list[str]:
    """What a line is known by from one run to the next: its table, what stands in it, and which of the equal ones it is."""
    seen: Counter[str] = Counter()
    found = []
    for line, _ in lines:
        mark = hashlib.sha256(f"{line.table}\0{line.text}".encode()).hexdigest()
        seen[mark] += 1
        found.append(f"{mark}#{seen[mark]}")
    return found


def list_left(notes: Notes, unread: Sequence[tuple[DumpLine, str]], total: int) -> LinesLeft:
    """Writes the list of these lines, each under the number that it had before."""
    kept = notes.notes_of_move(KEPT)
    numbers = dict(kept.get("numbers") or {})
    entries = []
    for mark, (line, why) in zip(_marks(unread), unread):
        number = numbers.setdefault(mark, max(numbers.values(), default=0) + 1)
        entry: dict[str, Any] = {
            "number": number, "table": line.table, "file": f"dumps/{line.table}.sql", "line": line.number, "why": why,
            "columns": list(columns_of(line.table)), "text": mask_values(line.text),
        }
        if line.row is None and (proposal := notes.proposal(line.table, line.text)):
            entry["proposal"] = mask_tree(proposal)
        entries.append(entry)
    notes.note_of_move(KEPT, {**kept, "numbers": numbers})
    path = notes.note_of_move(LIST, {"lines": sorted(entries, key=lambda entry: entry["number"])})
    return LinesLeft([f"dumps/{line.table}.sql line {line.number}: {why}" for line, why in unread], path, total)
