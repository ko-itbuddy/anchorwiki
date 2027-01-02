"""Past a limit the lessons that stand in no skill take too much of a conversation, and an AI is told to move a few of them into skills.

Here is how many, which first, and what the AI is told. The program takes nothing out of a file; it only writes the mark `held by:` once the
skill has the lesson. A hook loads this module: it needs the standard library and nothing else.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from gungye_wiki.domain.lesson_files import Lesson, lesson_id
from gungye_wiki.domain.lesson_page import as_it_stands, many, original

MOVE_PAST = 24_000  # letters of the lessons in no skill; past it an AI is told to move some
MOVE_AT_ONCE = 10
MOVE_TELLINGS = 3  # conversations that were told with not one more lesson marked; after them nobody is told
TOLD, LISTED = "move:", "listed:"  # before the marks in the history of what was shown


def waiting(lessons: Sequence[Lesson]) -> list[Lesson]:
    """In force, no mere proposal of an AI, and held by no skill or rule. One for each id."""
    return list({one.id: one for one in lessons if not (one.held_by or one.overruled_by or one.proposes)}.values())


def move_line(lessons: Sequence[Lesson], log: Callable[[], str]) -> str:
    """"" while they are few enough. `log`: how the work log is called where this is read; asked only when there is something to say."""
    rest = waiting(lessons)
    letters = sum(len(one.raw) for one in rest)
    if letters <= MOVE_PAST:
        return ""
    return (f"Gungye Wiki: {len(rest)} lessons ({letters} letters) are in no skill. After the user's present request is done, move a batch: "
            f"{log()} lessons --to-move")


def told_mark(lessons: Sequence[Lesson]) -> str:
    """The same as long as not one more lesson of these files is held by a skill."""
    places = " ".join(sorted({one.place for one in lessons}))
    return f"{TOLD}{lesson_id(places)}:{len({one.id for one in lessons if one.held_by and not one.overruled_by})}"


_STEPS = """For each of them:
1. Choose the skill or rule that it belongs to and open its source, not an installed plugin, a cache or a generated copy. Where there is only such a copy, leave the lesson and say so.
2. Write there what still holds, as a rule, with <!-- lesson:ID --> behind it. Never copy the `because` line, and no name, path or data of a project.
3. Take out an instruction that the lesson made outdated only in a file that git keeps and that had no uncommitted change before you started; elsewhere say so and leave it.
4. Then: {log} lessons --moved ID[,ID] SKILL
Do not commit or push: the changes stay in the work folder for the user."""
_PRIVATE = "  private: git does not keep this file. Into a skill that git keeps goes only a rule that says nothing of the project."


def move_page(batch: Sequence[tuple[Lesson, bool]], in_all: int, log: str) -> str:
    """The lessons of one batch, each with whether its file is private, and what to do with them. `log`: how the work log is called."""
    if not batch:
        return "no lesson waits to be moved into a skill"
    blocks = [f"{one.raw}\n{original(f'{one.place}:{one.line}', one.id)}" + (f"\n{_PRIVATE}" if private else "") for one, private in batch]
    head = f"{len(batch)} of {many(in_all, 'lesson')} in no skill, those that were listed longest ago first. {_STEPS.format(log=log)}"
    return as_it_stands("\n\n".join((head, *blocks)))


def next_batch(lessons: Sequence[Lesson], history: Sequence[str]) -> list[Lesson]:
    """Those listed longest ago first, and before them all that never were; then the oldest. `history`: the marks, the latest last."""
    last = {mark.removeprefix(LISTED): number for number, mark in enumerate(history) if mark.startswith(LISTED)}
    return sorted(waiting(lessons), key=lambda one: (last.get(one.id, -1), one.day, one.place, one.line))[:MOVE_AT_ONCE]
