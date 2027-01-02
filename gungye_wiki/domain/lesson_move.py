"""Past a limit the lessons that stand in no skill take too much of a conversation, and an AI is told to move a few of them into skills.

Here is how many, which first, and what the AI is told. The program takes nothing out of a file; it only writes the mark `held by:` once the
skill has the lesson. A hook loads this module: it needs the standard library and nothing else.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from gungye_wiki.domain.lesson_files import Lesson, lesson_id
from gungye_wiki.domain.lesson_page import as_it_stands, many, original
from gungye_wiki.domain.lessons_shown import LISTED, Shown

MOVE_PAST = 24_000  # letters of the lessons in no skill; past it an AI is told to move some
MOVE_AT_ONCE = 10
MOVE_TELLINGS = 3  # conversations that were told with not one more lesson marked; after them nobody is told
TOLD = "move:"  # before the mark in the history of what was shown that the user was told


def waiting(lessons: Sequence[Lesson]) -> list[Lesson]:
    """In force, no mere proposal of an AI, and held by no skill or rule. One for each id."""
    return list({one.id: one for one in lessons if not (one.held_by or one.overruled_by or one.proposes)}.values())


def move_line(lessons: Sequence[Lesson], log: str) -> str:
    """"" while they are few enough. `log`: how the work log is called, which has to run as it stands where this is read."""
    rest = waiting(lessons)
    letters = sum(len(one.raw) for one in rest)
    if letters <= MOVE_PAST:
        return ""
    return (f"Gungye Wiki: {len(rest)} lessons ({letters} letters) are in no skill. After the user's present request is done, move a batch: "
            f"{log} lessons --to-move")


def told_mark(lessons: Sequence[Lesson]) -> str:
    """The same as long as not one more lesson of these files is held by a skill."""
    places = " ".join(sorted({one.place for one in lessons}))
    return f"{TOLD}{lesson_id(places)}:{len({one.id for one in lessons if one.held_by and not one.overruled_by})}"


_STEPS = """For each of them:
1. Choose the skill or rule that it belongs to and open its source, not an installed plugin, a cache or a generated copy. Where there is only such a copy, leave the lesson and say so.
2. Write there what still holds, as a rule, with <!-- lesson:ID --> behind it. Never copy the `because` line, and no name, path or data of a project.
3. Where the lesson and an instruction there say opposite things, decide by evidence; that one of them is newer is no reason by itself. What can be checked (behaviour, a path, a command, a number): check it now in the code, by a run or in the official documentation. What the user wants (a rule of work, a preference): the user's own words count, as the `because` line, the instruction or the git history quotes them; only between two sayings of the user does the later one count. Neither decides, or both sides are weak: change nothing, do not mark the lesson, show the user both texts with their evidence and ask one question; if nobody can answer now, say so and leave it. The lesson holds: change the instruction. The instruction holds: keep its words. Either way put <!-- lesson:ID --> behind it, run step 5 and tell the user in one line what was decided and by which evidence (file and line with commit, the command, or the user's words).
4. Take out an instruction that the lesson made outdated only in a file that git keeps and that had no uncommitted change before you started; elsewhere say so and leave it.
5. Then: {log} lessons --moved ID [ID ...] SKILL
Do not commit or push: the changes stay in the work folder for the user."""
_PRIVATE = "  private: git does not keep this file. Into a skill that git keeps goes only a rule that says nothing of the project."


def move_page(batch: Sequence[tuple[Lesson, bool]], in_all: int, log: str) -> str:
    """The lessons of one batch, each with whether its file is private, and what to do with them. `log`: how the work log is called."""
    if not batch:
        return "no lesson waits to be moved into a skill"
    blocks = [f"{one.raw}\n{original(f'{one.place}:{one.line}', one.id)}" + (f"\n{_PRIVATE}" if private else "") for one, private in batch]
    head = f"{len(batch)} of {many(in_all, 'lesson')} in no skill, listed longest ago first, then those of the most conversations. {_STEPS.format(log=log)}"
    return as_it_stands("\n\n".join((head, *blocks)))


def next_batch(lessons: Sequence[Lesson], shown: Sequence[Shown]) -> list[Lesson]:
    """Those listed longest ago first, and before them all that never were: of these, first what came up in the most conversations, then the
    oldest. `shown`: the record of this computer, the latest last."""
    last = {one.id.removeprefix(LISTED): number for number, one in enumerate(shown) if one.id.startswith(LISTED)}
    came_up = Counter(lesson for lesson, _ in {(one.id, one.conversation) for one in shown if one.conversation})
    order = sorted(waiting(lessons), key=lambda one: (last.get(one.id, -1), -came_up[one.id], one.day, one.place, one.line))
    return order[:MOVE_AT_ONCE]
