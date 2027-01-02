"""Give an AI the next lessons to move into skills, and mark as moved only what the skill really has."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from typing import Protocol

from gungye_wiki.domain.lesson_files import Lesson, with_held
from gungye_wiki.domain.lesson_move import LISTED, next_batch, waiting
from gungye_wiki.domain.lesson_page import on_one_line
from gungye_wiki.domain.lessons_shown import Shown


class LessonMoveStore(Protocol):
    def read(self, cwd: str) -> Sequence[Lesson]: ...
    def history(self, today: date) -> Sequence[Shown]: ...
    def note(self, marks: Sequence[str], today: date) -> None: ...
    def kept_by_git(self, place: str) -> bool: ...
    def sources(self, name: str, cwd: str) -> Sequence[tuple[str, str]]: ...
    def change(self, place: str, change: Callable[[bytes], bytes]) -> None: ...


class LessonMoves:
    def __init__(self, store: LessonMoveStore) -> None:
        self.store = store

    def to_move(self, cwd: str, today: date) -> tuple[list[tuple[Lesson, bool]], int]:
        """The next batch, each with whether its file is private, and how many wait in all."""
        lessons = self.store.read(cwd)
        batch = next_batch(lessons, self.store.history(today))
        self.store.note([LISTED + one.id for one in batch], today)
        return [(one, not self.store.kept_by_git(one.place)) for one in batch], len(waiting(lessons))

    def moved(self, ids: Sequence[str], skill: str, cwd: str) -> list[tuple[str, str]]:
        """Marks each lesson that the source of the skill has. For each id why it was left as it is, "" when it is marked."""
        lessons = [one for one in self.store.read(cwd) if not one.overruled_by]
        sources = self.store.sources(skill, cwd)
        return [(one, self._mark(one, skill, [x for x in lessons if x.id == one], sources)) for one in dict.fromkeys(ids)]

    def _mark(self, one: str, skill: str, found: Sequence[Lesson], sources: Sequence[tuple[str, str]]) -> str:
        if not found:
            return "no lesson in force here has this id"
        places = dict.fromkeys(x.place for x in found if not x.held_by)
        if not places:
            return f"it is marked as held by `{found[0].held_by}` already"
        if not any(f"<!-- lesson:{one} -->" in text for _, text in sources):
            looked = ", ".join(on_one_line(file) for file, _ in sources) or "no file"
            return (f"<!-- lesson:{one} --> stands in no source of `{skill}`. Looked in: {looked}. An installed plugin or extension, a cache and "
                    "a generated or ignored copy do not count, and a source of the skill counts before a copy beside it")
        for place in places:
            try:
                self.store.change(place, lambda data: with_held(data, one, skill))
            except (OSError, ValueError) as exc:
                return f"the file of the lesson could not be changed: {exc}"
        return ""
