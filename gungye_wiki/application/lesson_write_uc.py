"""Write into a registered file of lessons: new ones, the mark on one that turned out wrong, and that one was learned once more.

Another program, or a person, may write there at the same moment. So a file is only replaced while it holds what was read, and else read again.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace

from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.application.log_index_uc import CannotIndex
from gungye_wiki.domain.lesson_files import Lesson, read_lessons, with_backing, with_lesson, with_one_more_use, with_overruled
from gungye_wiki.domain.log_lessons import nearly_the_same
from gungye_wiki.domain.model import Source
from gungye_wiki.ports.protocols import DumpCodec, LessonFiles, WorkspaceFS

_TRIES = 5
_AGAIN = "was changed again and again while it was written"
_EMPTY = b"# Lessons\n\n"


@dataclass(frozen=True)
class New:
    lesson: Lesson
    corrects: tuple[str, ...] = ()  # ids of lessons that stand in the same source
    said: str = ""  # the words of the user, with which it also overrules a lesson that is theirs
    proposal: bool = False


def lessons_there(files: LessonFiles, src: Source) -> list[Lesson]:
    """All that can be read now, each with the name of its file as its place. Raises `OSError` when the source as a whole cannot be read."""
    return [lesson for name, data in _texts(files, src).items() for lesson in read_lessons(data, place=name).lessons]


def said_by(there: Sequence[Lesson], new: Lesson, but: Collection[str] = ()) -> Lesson | None:
    """The lesson that says nearly the same as a new one; one that holds comes before one that was overruled. `but`: those that it corrects."""
    alike = [
        one for one in there
        if one.id == new.id or one.id not in but and nearly_the_same(f"{one.why} -> {one.sentence}", f"{new.why} -> {new.sentence}")]
    return min(alike, key=lambda one: (one.id != new.id, bool(one.overruled_by)), default=None)


@locks_dumps
def write_lessons(
    files: LessonFiles, fs: WorkspaceFS, codec: DumpCodec, src: Source, given: Sequence[New], *, dump_dir: str, confirmed: Collection[str] = (),
) -> list[Lesson]:
    """All of these lessons, which are of one day, go into one file, or none does. Returns them as they stand, with their file as their place.

    What they correct is marked behind them, as it may stand in the file of another month: a stop between the two loses no lesson.
    `confirmed`: ids of lessons that a person confirmed. Like those that the user wrote, they hold until the user says something else.
    """
    name, mine = files.file_for(src, given[0].lesson.day), set[str]()
    for _ in range(_TRIES):
        there = _texts(files, src, needed=name)
        after = _with_new(there, name, given, mine, confirmed)
        at = {one.id: one for file in sorted(after, reverse=True) for one in read_lessons(after[file], place=file).lessons}
        if lost := [one.lesson.id for one in given if one.lesson.id not in at]:
            raise CannotIndex(f"{lost[0]} would stand in {name} where nothing is read any more; divide that file into files for each month such as 2026-12.md")
        if name in after and not _exchange(files, fs, src, name, there, after):
            continue
        mine |= {one.lesson.id for one in given}
        if all(_exchange(files, fs, src, other, there, after) for other in sorted(after) if other != name):
            return [at[one.lesson.id] for one in given]
    raise CannotIndex(
        f"{', '.join(sorted(mine))} was written, but a file with a lesson that it corrects {_AGAIN}. Run this again" if mine else
        f"{name} {_AGAIN}; nothing was added. Run this again")


@locks_dumps
def learned_again(files: LessonFiles, fs: WorkspaceFS, codec: DumpCodec, src: Source, there: Lesson, *, dump_dir: str) -> int:
    """Counts a lesson that stands there one up; returns how often it was used now."""
    for _ in range(_TRIES):
        before = files.read(src, there.place)
        after = with_one_more_use(before, there.id)
        if files.write(fs, src, there.place, before, after):
            return next(one.used for one in read_lessons(after).lessons if one.id == there.id)
    raise CannotIndex(f"{there.place} {_AGAIN}; nothing was counted")


def _texts(files: LessonFiles, src: Source, needed: str = "") -> dict[str, bytes]:
    """The files that can be read. Only one that is `needed` stops the others with it."""
    found = {}
    for name in files.list_files(src):
        try:
            found[name] = files.read(src, name)
        except OSError:
            if name == needed:
                raise
    return found


def _with_new(
    there: Mapping[str, bytes], name: str, given: Sequence[New], mine: Collection[str], confirmed: Collection[str],
) -> dict[str, bytes]:
    """The files as they are to be. `mine`: lessons that this command has written already."""
    texts = dict(there)
    for one in given:
        new, old = one.lesson, next((x for file, data in texts.items() for x in read_lessons(data, place=file).lessons if x.id == one.lesson.id), None)
        if old is None:
            texts[name] = with_lesson(texts.get(name, _EMPTY), new)
            old = replace(new, place=name)
        elif new.id not in mine and (old.overruled_by or not one.corrects):  # one that holds may take the place of another
            raise CannotIndex(f"{new.id} stands in {old.place}:{old.line} already; nothing was written")
        only_proposed = dict.fromkeys(old.proposes)
        for wrong in one.corrects:
            holders = {file: of_user for file, data in texts.items() if (of_user := [x.of_user for x in read_lessons(data).lessons if x.id == wrong])}
            if not holders:
                raise CannotIndex(f"no lesson there has the id {wrong}; nothing was written")
            if (one.proposal or wrong in confirmed or any(map(any, holders.values()))) and not (one.said or new.by_user):
                only_proposed[wrong] = None
                continue
            only_proposed.pop(wrong, None)
            for file in holders:
                texts[file] = with_overruled(texts[file], wrong, new.id)
        if one.corrects:
            texts[old.place] = with_backing(texts[old.place], new.id, tuple(only_proposed), one.said, new.day)
    return texts


def _exchange(files: LessonFiles, fs: WorkspaceFS, src: Source, name: str, there: Mapping[str, bytes], after: Mapping[str, bytes]) -> bool:
    return there.get(name) == after[name] or files.write(fs, src, name, there.get(name), after[name])
