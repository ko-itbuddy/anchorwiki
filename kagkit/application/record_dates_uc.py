"""Since when the rows of a KB say what they say, from its git history: for a KB that did not store it."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from kagkit.domain.model import Rows
from kagkit.domain.record_date import Seen
from kagkit.domain.row_hash import content_key, row_key_for_row
from kagkit.ports.protocols import DumpCodec
from kagkit.ports.record_history import DumpLine, RecordHistory

_ROWS = ("node", "edge")
Said = tuple[str, ...]
"""What a row and its evidence say: the sorted short hashes of their contents."""


def _short(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:20]


class _Lines:
    """Reads lines of the dumps; one that came before is not parsed again."""

    def __init__(self, codec: DumpCodec) -> None:
        self.codec = codec
        self.known: dict[tuple[str, str], tuple[str, str] | None] = {}

    def read(self, line: DumpLine) -> tuple[str, str] | None:
        """Short hashes of the key of the row it belongs to, and of what it says."""
        place = line.table, line.text
        if place not in self.known:
            self.known[place] = None
            if line.table in (*_ROWS, "evidence"):
                try:
                    row = self.codec.parse_table(line.table, line.text)[0]
                    key = str(row["row_key"]) if line.table == "evidence" else row_key_for_row(line.table, row)
                    self.known[place] = _short(key), _short(content_key(line.table, row))
                except (ValueError, KeyError, IndexError):
                    pass  # a line of an older format says nothing about the rows of today
        return self.known[place]

    def said(self, lines: Iterable[DumpLine]) -> dict[str, Said]:
        found: dict[str, list[str]] = {}
        for line in lines:
            if (read := self.read(line)) is not None:
                found.setdefault(read[0], []).append(read[1])
        return {key: tuple(sorted(contents)) for key, contents in found.items()}


def _age(seen: Seen) -> tuple[datetime, bool]:
    return datetime.fromisoformat(seen.at), not seen.or_earlier


@dataclass
class _Known:
    """What the history showed, by the short hash of the row key."""

    held: dict[str, tuple[Said, Seen]] = field(default_factory=dict)
    """What the row says in the latest commit, and since when without a break."""
    first: dict[str, Seen] = field(default_factory=dict)
    """The oldest commit that brought the row, on whatever branch: the order of reading does not count."""

    def read(self, lines: _Lines, history: RecordHistory) -> None:
        states: dict[str, dict[str, tuple[Said, Seen]]] = {}
        for change in history.changes():
            before = [states[p] for p in change.parents]
            held = before[0] if before else {}
            for parent in change.not_needed_later:
                del states[parent]
            if change.parents and change.parents[0] in states:
                held = dict(held)
            more: dict[str, Counter[str]] = {}
            came: Counter[str] = Counter()  # the row itself, not only evidence for it
            older: set[str] = set()
            begun: set[str] = set()
            for line, step in [*((a, 1) for a in change.added), *((r, -1) for r in change.removed)]:
                if (read := lines.read(line)) is None:
                    continue
                more.setdefault(read[0], Counter())[read[1]] += step
                if line.or_earlier:
                    older.add(read[0])
                if line.table != "evidence":
                    came[read[0]] += step
                    if line.or_earlier:
                        begun.add(read[0])
            for key in (k for k, n in came.items() if n > 0):
                # A merge does not bring what one of its branches had already.
                if key not in self.first or not any(key in b for b in before[1:]):
                    here = Seen(change.at, key in begun)
                    self.first[key] = min(self.first.get(key, here), here, key=_age)
            for key, steps in more.items():
                had = held.get(key)
                counts = Counter(had[0] if had else ())
                counts.update(steps)
                said = tuple(sorted(counts.elements()))
                if had and had[0] == said:
                    continue
                if not said:
                    held.pop(key, None)
                    continue
                # What a merge takes over from a branch is as old as on that branch.
                taken = next((b[key][1] for b in before[1:] if key in b and b[key][0] == said), None)
                held[key] = said, taken or Seen(change.at, came[key] > 0 and key in older)
            states[change.commit] = self.held = held


def dates_of_all(rows: Rows, codec: DumpCodec, history: RecordHistory) -> dict[str, tuple[Seen | None, Seen | None]]:
    """Row key of every node and edge -> since when it exists, and since when it says what it says."""
    keys = {row_key_for_row(table, row) for table in _ROWS for row in rows.table(table)}
    lines, known = _Lines(codec), _Known()
    known.read(lines, history)
    said = lines.said(history.now())
    found = {}
    for key in keys:
        short = _short(key)
        contents, when = known.held.get(short, ((), None))
        found[key] = known.first.get(short), when if contents and contents == said.get(short) else None
    return found
