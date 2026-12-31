"""Since when a cited text is known to have changed, where git cannot tell: the table `note`.

A line has no text of its own, so it can neither hold a secret nor tell of another KB.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from gungye_wiki.domain import tsid
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.row_hash import cited_subject
from gungye_wiki.domain.row_time import as_text

STALE = "stale"
REASON = "the original has changed"
_SUBJECT = re.compile(r"[^|\n\r]+\|[0-9a-f]{64}")


@dataclass(frozen=True)
class Seen:
    """What a command found when it read originals just now, by the subject of the cited text."""

    differs: frozenset[str] = frozenset()  # and git has no date for the change
    holds: frozenset[str] = frozenset()


def subject_of(evidence: Mapping[str, Any]) -> str:
    return cited_subject(str(evidence["source"]), str(evidence["locator_json"]), str(evidence["anchor_json"]))


class Compared:
    """Which cited texts still hold and which changed, of those whose original was read just now."""

    def __init__(self, known: Collection[str]) -> None:
        self.known = known  # texts whose change was noticed before
        self.differs: set[str] = set()
        self.holds: set[str] = set()

    def saw(self, ev: Mapping[str, Any], differs: bool, git_knows: Callable[[], bool] = lambda: False) -> None:
        subject = subject_of(ev)
        if not differs:
            self.holds.add(subject)
        elif subject in self.known or not git_knows():
            self.differs.add(subject)

    def seen(self) -> Seen:
        # Two sources can hold one text in the same place: what differs anywhere is noted.
        return Seen(frozenset(self.differs), frozenset(self.holds - self.differs))


def note_problem(row: Mapping[str, Any]) -> str:
    if row["kind"] != STALE or row["reason"] != REASON or not _SUBJECT.fullmatch(str(row["subject"])):
        return "it is not what this program writes"
    return "" if row["noticed_at"] else "noticed_at is missing"


def noticed(lines: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """Subject -> when the change was first noticed. A merge may leave several lines for one."""
    found: dict[str, str] = {}
    for line in lines:
        at, subject = str(line["noticed_at"]), str(line["subject"])
        found[subject] = min(found.get(subject, at), at)
    return found


def notes_after(known: Mapping[str, str], stored: Rows, new: Rows, seen: Seen, now: datetime) -> dict[str, str]:
    """The notes that belong beside `new`. A text that was read anew from its original holds again."""
    if not known and not seen.differs:
        return {}
    cited, before = _subjects(new), _subjects(stored)
    kept = {s: at for s, at in known.items() if s in before and s not in seen.holds}
    return {s: at for s, at in ({s: as_text(now) for s in seen.differs} | kept).items() if s in cited}


def _subjects(rows: Rows) -> Collection[str]:
    return {subject_of(e) for e in rows.table("evidence")}


def note_lines(notes: Mapping[str, str]) -> list[dict[str, Any]]:
    return [{"kind": STALE, "subject": s, "reason": REASON, "noticed_at": at} for s, at in sorted(notes.items())]


def note_number(line: Mapping[str, Any]) -> int:
    """The key of a note never changes, so its number is worked out each time."""
    return tsid.from_key("note", (line["kind"], line["subject"]))
