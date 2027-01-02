"""Which lessons this computer has shown, and in which conversation: so a hook repeats none, and a lesson that nobody ever sees can be found.

One line for each: day, conversation, helper agent and id, with a tab between them. It tells of this computer alone and never reaches git. A
hook loads this module: it needs the standard library and nothing else.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import astuple, dataclass
from datetime import date, timedelta

from gungye_wiki.domain.signs import is_date

KEPT_DAYS = 90
LISTED = "listed:"  # before the id of a lesson that a batch for moving has listed: kept for good, one line for each
CLEARED = " cleared"  # stands as the helper agent once the conversation forgot the lesson. `history_cell` returns no name with a space in front
_LONGEST = 200  # letters. A conversation is named by the program that runs it


@dataclass(frozen=True)
class Shown:
    day: str
    conversation: str
    agent: str
    id: str  # of the lesson in a file, or of the row for a line of a day


def history_cell(text: str) -> str:
    return " ".join(text.split())[:_LONGEST]


def written(shown: Iterable[Shown]) -> str:
    return "".join("\t".join(cell if cell == CLEARED else history_cell(cell) for cell in astuple(one)) + "\n" for one in shown)


def read_shown(text: str) -> list[Shown]:
    """A line that was torn is none."""
    cells = (line.split("\t") for line in text.split("\n"))
    return [Shown(*four) for four in cells if len(four) == 4 and is_date(four[0]) and four[3]]


def first_day(today: date) -> str:
    """The oldest day that is still kept."""
    return (today - timedelta(days=KEPT_DAYS)).isoformat()


def still_kept(row: Shown, today: date) -> bool:
    """Whether a row stays. What was listed stays however old it is, or a lesson would count as never listed again."""
    return row.day >= first_day(today) or row.id.startswith(LISTED)
