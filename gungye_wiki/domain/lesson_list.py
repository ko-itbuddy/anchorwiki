"""What the hook has to know of a work log and cannot see in the files of lessons themselves. No word of a lesson is in it.

The hook opens no knowledge base, no git and no server. It reads this list, and then the lessons where they stand. A hook loads this module:
it needs the standard library and nothing else.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field

FORM = 1


@dataclass(frozen=True)
class ListedFiles:
    """One registered file of lessons, or a folder of them."""

    source: str
    place: str
    project: str = ""  # "": for every project
    lessons: int = 0  # as many had the last index, to be told when the file is away
    hidden: tuple[str, ...] = ()  # ids that are not shown: refuted by a review, deleted, or never stored for what they hold
    clones: tuple[str, ...] = ()  # git folders of the project; all worktrees of a clone share one


@dataclass(frozen=True)
class ListedLine:
    """A lesson in force that stands in the file of a day."""

    day: str
    line_id: str
    project: str


@dataclass(frozen=True)
class LessonList:
    kb: str = ""
    log: str = ""  # the folder of the days
    files: tuple[ListedFiles, ...] = ()
    lines: tuple[ListedLine, ...] = ()
    open: Mapping[str, Mapping[str, int]] = field(default_factory=dict)  # project -> type of line -> how many are not done


def as_json(listed: LessonList) -> str:
    return json.dumps({"form": FORM, **asdict(listed)}, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def from_json(text: str) -> LessonList | None:
    """None for a list of another form: a newer program wrote it, or somebody by hand."""
    try:
        data = json.loads(text)
        if not isinstance(data, dict) or data.pop("form") != FORM:
            return None
        if not isinstance(data.get("kb", ""), str) or not isinstance(data.get("log", ""), str):
            return None
        files = tuple(
            ListedFiles(
                source=one["source"], place=one["place"], project=one.get("project", ""),
                lessons=one.get("lessons", 0), hidden=tuple(one["hidden"]), clones=tuple(one["clones"]),
            )
            for one in data.pop("files")
        )
        if not all(
            isinstance(f.source, str) and isinstance(f.place, str) and isinstance(f.project, str)
            and type(f.lessons) is int and all(isinstance(x, str) for x in (*f.hidden, *f.clones))
            for f in files
        ):
            return None
        lines = tuple(ListedLine(**one) for one in data.pop("lines"))
        if not all(isinstance(item.day, str) and isinstance(item.line_id, str) and isinstance(item.project, str) for item in lines):
            return None
        return LessonList(files=files, lines=lines, **data)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
