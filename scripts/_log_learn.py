"""Where a new lesson is written: into the registered file of its project, or into the day where there is none.

There is one place for each lesson. A correction goes where the wrong one stands, and a line that says more than such a file can hold stays a
line of the day.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from gungye_wiki.adapters.lesson_folder import LessonFolder
from gungye_wiki.adapters.vcs.trust import shown
from gungye_wiki.application.lesson_doubles_uc import ALL, OF_A_FILE, OF_A_LINE
from gungye_wiki.application.lesson_write_uc import New, learned_again, lessons_there, said_by, write_lessons
from gungye_wiki.application.log_add_uc import said_in_days
from gungye_wiki.application.log_index_uc import CannotIndex
from gungye_wiki.application.sources import resolve_source
from gungye_wiki.domain.lesson_doubles import is_filled_in
from gungye_wiki.domain.lesson_files import Lesson, WrongLesson, lesson_id, new_lesson, said_id
from gungye_wiki.domain.log_lessons import nearly_the_same
from gungye_wiki.domain.log_lines import AGENT, LESSON, PERSON, Line, lesson_parts
from gungye_wiki.domain.model import Source
from gungye_wiki.domain.refuted import refuted_rows
from gungye_wiki.domain.row_hash import passed_by_person
from gungye_wiki.domain.shell_words import quoted
from gungye_wiki.domain.source_state import is_read
from scripts._log_lessons import from_home
from scripts._log_shared import command, sources_of_lessons
from scripts._wiring import KBContext

THEIR_WORDS = "<what the user said>"
THE_WORK = "<the work it applies to>"
_HOLDS = {"when", "files", "corrects", "by"}  # the keys of a line that a file of lessons has a place for


@dataclass(frozen=True)
class Registered:
    """A file of lessons, or a folder of them, that can be read now."""

    source: Source
    project: str  # "" = for every project

    def node(self, one: str) -> str:
        return f"{OF_A_FILE}{self.source.name}.{one}"

    def at(self, name: str, *lines: int) -> str:
        place = Path(self.source.location)
        return f"{from_home(place if place.is_file() else place / name)}:{', '.join(map(str, lines))}"


class Places:
    """The registered files as this command finds them, and what stands in them."""

    def __init__(self, ctx: KBContext) -> None:
        self._ctx, self._gate = ctx, LessonFolder(Path(ctx.kb_dir))
        self._there: list[tuple[Registered, list[Lesson]]] = []
        self._not_read: list[tuple[str, str]] = []  # project, and what is told
        for raw in filter(is_read, sources_of_lessons(ctx)):
            at = Registered(resolve_source(raw, str(ctx.kb_dir), ctx.fs), str(json.loads(str(raw["settings_json"] or "{}")).get("project") or ""))
            try:
                self._there.append((at, lessons_there(self._gate, at.source)))
            except OSError as exc:
                self._not_read.append((at.project, f"{from_home(Path(at.source.location))}: {exc}"))

    def named(self, source: str) -> Registered | None:
        return next((at for at, _ in self._there if at.source.name == source), None)

    def place_for(self, project: str, corrects: Sequence[str] = ()) -> tuple[Registered | None, tuple[str, ...]]:
        """Where a lesson of this project belongs, None for the day, and by which ids the lessons that it corrects are known there."""
        project = "" if project == ALL else project
        if corrects:
            return self._where_they_stand(project, corrects)
        if at := next((at for at, _ in self._there if at.project == project), None):
            return at, ()
        for why in [why for of, why in self._not_read if of == project]:
            print(f"NOT read: {why}; the lesson goes into the day instead", file=sys.stderr)
        self._not_read = [one for one in self._not_read if one[0] != project]  # it is told once
        return None, ()

    def _where_they_stand(self, project: str, corrects: Sequence[str]) -> tuple[Registered | None, tuple[str, ...]]:
        found = [self._holder(one) for one in corrects]
        places = {at.source.name: at for at, _ in found if at}
        if not places:
            return None, tuple(corrects)
        if len(places) > 1 or not all(at for at, _ in found):
            raise CannotIndex("the lessons that it corrects stand in different places; correct them one by one. Nothing was written")
        at = next(iter(places.values()))
        if at.project != project:
            raise CannotIndex(
                f"{found[0][1]} is a lesson for {shown(at.project) if at.project else 'every project'}; "
                f"say --project {quoted(shown(at.project or ALL))}, or leave --corrects out. Nothing was written")
        return at, tuple(one for _, one in found)

    def _holder(self, one: str) -> tuple[Registered | None, str]:
        """The file with this lesson. The id of a line that only repeats a lesson of a file means that one."""
        for at, lessons in self._there:
            if any(lesson.id == one for lesson in lessons):
                return at, one
        with self._ctx.codec.look(str(self._ctx.dump_dir), "node") as unit:
            attrs = [json.loads(str(row["attrs_json"])) for row in unit.find("node", type=LESSON) if str(row["id"]).startswith(OF_A_LINE)]
        says = {said_id(str(line.get("next_time") or "")) for line in attrs if line.get("line_id") == one}
        return next(((at, lesson.id) for at, lessons in self._there for lesson in lessons if says and said_id(lesson.sentence) in says), (None, one))

    def said_already(self, project: str, new: Lesson, corrects: Collection[str] = ()) -> str:
        """What is told when a lesson of this project, or one for every project, says nearly the same; "" when none does."""
        near = [(at, lessons) for of in dict.fromkeys(("" if project == ALL else project, "")) for at, lessons in self._there if at.project == of]
        out = self._reviewed()[0] if near else ()
        for at, lessons in near:
            old = said_by(lessons, new, corrects)
            if old is None:
                if f"node:{at.node(new.id)}" in out and at is near[0][0]:
                    return f"{new.id} says the same, and it was taken out or refuted"
                continue
            if corrects and old.id == new.id and not old.overruled_by:
                continue  # it takes the place of the one that is wrong
            said = f"{old.id} says nearly the same ({at.at(old.place, old.line)})"
            if f"node:{at.node(old.id)}" in out:
                return f"{said}, and it was taken out or refuted"
            if old.overruled_by:
                return f"{said}, and it was overruled by {', '.join(old.overruled_by)}: {command(self._ctx.named, 'lessons', '--id', old.id)}"
            if waits := next((one for one in corrects if one in old.proposes), ""):
                return f"{said}, as a proposal instead of {waits}. {when_the_user_says_so(self._ctx, old, at.project, waits)}"
            used = learned_again(self._gate, self._ctx.fs, self._ctx.codec, at.source, old, dump_dir=str(self._ctx.dump_dir))
            return f"{said}; used {used} now"
        return ""

    def _reviewed(self) -> tuple[Collection[str], Collection[str]]:
        """Keys of the rows that somebody deleted or refuted: such a lesson is not shown, though its file may still have it. And of those that a
        person confirmed."""
        with self._ctx.codec.look(str(self._ctx.dump_dir)) as seen:
            rows = seen.everything()
            return {*seen.deletions().keys(), *refuted_rows(rows)}, passed_by_person(rows).keys()

    def write(self, at: Registered, given: Sequence[New]) -> list[Lesson]:
        """All of them, or none. Returns them as they stand now."""
        out, passed = self._reviewed()
        if gone := next((one.lesson.id for one in given if f"node:{at.node(one.lesson.id)}" in out), None):
            raise CannotIndex(f"{gone} says the same, and it was taken out or refuted; nothing was written")
        return write_lessons(
            self._gate, self._ctx.fs, self._ctx.codec, at.source, given, dump_dir=str(self._ctx.dump_dir),
            confirmed={wrong for one in given for wrong in one.corrects if f"node:{at.node(wrong)}" in passed})

    def of(self, at: Registered, ids: Collection[str]) -> list[Lesson]:
        """The lessons with these ids, as they stood there when the command began."""
        return [lesson for of, lessons in self._there if of is at for lesson in lessons if lesson.id in ids]


def when_the_user_says_so(ctx: KBContext, new: Lesson, project: str, wrong: str) -> str:
    """What is missing for a lesson that only proposes to overrule one of the user."""
    again = command(
        ctx.named, "learn", new.why, new.sentence, "--project", project or ALL, "--when", new.when or THE_WORK,
        *(["--files", ",".join(new.files)] if new.files else []), "--corrects", wrong, "--said", THEIR_WORDS)
    return f"Missing: --said. Ask the user; when they agree, this overrules it, with what they said: {again}"


def words_of_user(said: str | None, new: Lesson) -> str:
    """What the user said, "" where nobody claims that they did. No program can prove it, so the words stand in the file for the user to see."""
    if said is None:
        return ""
    words = " ".join(said.split())

    def bare(text: str) -> str:
        return "".join(c for c in text.casefold() if c.isalnum())

    if not bare(words) or words == THEIR_WORDS:
        raise CannotIndex("--said is empty. It takes what the user said, in their own words; nothing was written")
    if bare(words) in (bare(new.sentence), bare(new.why), bare(new.why + new.sentence)):
        raise CannotIndex("--said only repeats the new lesson. It takes what the user said, in their own words; nothing was written")
    return words


def as_lesson(line: Line, day: str, by: str = "") -> Lesson:
    """A line of the log in the form of a file of lessons. Raises `CannotIndex`, and never with a word of it."""
    try:
        return _in_a_file(line, day, by, ", ".join(line.keys.get("when", ())))
    except WrongLesson as exc:
        raise CannotIndex(f"{exc}; nothing was written") from None


def _in_a_file(line: Line, day: str, by: str, when: str) -> Lesson:
    happened, then = lesson_parts(line.said) or ("", "")
    files = tuple(name for value in line.keys.get("files", ()) for part in value.split(",") if (name := part.strip()))
    return new_lesson(then, happened, day, files=files, when=when, by_user=(line.by or by) == PERSON)


def moved(line: Line) -> Lesson:
    """A line of a day as the lesson of a file that it becomes, with its own day. Raises `WrongLesson` when a file has no place for all that it says."""
    if more := [*sorted(line.keys.keys() - {"when", "files", "by", "sessions"}), *(["lines below it"] if line.below else [])]:
        raise WrongLesson(f"a file has no place for its {', '.join(more)}")
    when = ", ".join(line.keys.get("when", ()))
    _, then = lesson_parts(line.said) or ("", "")
    return _in_a_file(line, line.day, "", "" if is_filled_in(when, line.project, then) else when)


def alike(line: Line) -> Lesson:
    """The same only to compare it: a day has room for texts that a file of lessons has not."""
    happened, then = lesson_parts(line.said) or ("", "")
    return Lesson(lesson_id(then), then, happened)


def fits_a_file(line: Line) -> bool:
    """Whether a file of lessons has a place for all that this line says. An id of its own, a ticket or a day to look again needs a line of the day."""
    return line.type == LESSON and not line.line_id and line.keys.keys() <= _HOLDS and line.by in ("", AGENT, PERSON)


def in_one_place(files: Places, lines: Iterable[Line]) -> tuple[Registered | None, list[tuple[str, ...]]]:
    """Where these lines belong, None for the day, and which lessons each of them corrects there. They are written together or not at all."""
    found = [files.place_for(line.project, line.refs("corrects")) if fits_a_file(line) else (None, ()) for line in lines]
    places = {at.source.name if at else "" for at, _ in found}
    if len(places) > 1:
        raise CannotIndex("these lines belong in different places; add those of each project by themselves. Nothing was written")
    return found[0][0], [corrects for _, corrects in found]


def said_in_the_log(ctx: KBContext, line: Line, wrong: Sequence[Lesson]) -> Line | None:
    """The line of a day that says nearly the same. `wrong`: what the new lesson corrects. A line that is a double of that one is made one with it by this."""
    alike_there = said_in_days(ctx.fs, ctx.codec, ctx.pack, line, kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir))

    def double(there: Line) -> bool:
        says = said_id((lesson_parts(there.said) or ("", ""))[1])
        return any(says == said_id(one.sentence) or nearly_the_same(there.said, f"{one.why} -> {one.sentence}") for one in wrong)

    return next((there for there in alike_there if not double(there)), None)
