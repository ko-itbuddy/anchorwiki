"""What is printed of the lessons that fit: the counts first, then each lesson whole with its place. The command and the hook print by this.

Nothing here cuts a lesson. One without room is counted as not shown, so nobody takes a part for all. A hook loads this module: it needs the
standard library and nothing else.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from gungye_wiki.domain.shell_words import quoted

MOST_SHOWN, MOST_LETTERS = 50, 24_000  # at one question, unless somebody asks for more
MOST_LINES = 5  # numbers of lines that are named one by one
UNCHECKED = "미확인"


@dataclass(frozen=True)
class Counts:
    fit: int
    of: int  # all that are in force
    files: int
    overruled: int = 0  # fit too, and are not shown

    @property
    def all_of_them(self) -> str:
        return f"{many(self.of, 'lesson')} in {many(self.files, 'file')}"


def many(number: int, what: str) -> str:
    return f"{number} {what}{'' if number == 1 else 's'}"


def _was(number: int) -> str:
    return "was" if number == 1 else "were"


def on_one_line(name: str) -> str:
    """A name or path as part of one line. A repository chooses it, and with a line break it would add a line of its own to what an AI reads."""
    return "\N{REPLACEMENT CHARACTER}".join(f"{name}.".splitlines())[:-1]  # the "." keeps a break at the end


@dataclass(frozen=True)
class Holding:
    """A file of a skill or rule that has the mark of a lesson, as the tool that asks sees it."""

    name: str  # of the skill or rule
    file: str
    always: bool = False  # the tool that asks loads the file in every conversation
    opened_by: str = ""  # opening the skill of this name puts the file into the conversation

    def is_read(self, opened: Collection[str]) -> bool:
        """False whenever that cannot be told."""
        return self.always or bool(self.opened_by) and self.opened_by in opened


def held_lines(holdings: Iterable[Holding]) -> list[str]:
    """One line for each skill or rule, in place of the lessons that it holds. One holding for each lesson."""
    counts: dict[str, int] = {}
    files: dict[str, dict[str, None]] = {}
    for one in holdings:
        counts[one.name] = counts.get(one.name, 0) + 1
        files.setdefault(one.name, {})[one.file] = None
    return [f"{many(number, 'lesson')} for this work {'is' if number == 1 else 'are'} written in the skill or rule `{on_one_line(name)}`, not repeated here. "
            f"Open it: {', '.join(map(on_one_line, files[name]))}" for name, number in counts.items()]


def with_room(texts: Sequence[str], most: int = MOST_SHOWN, letters: int | None = MOST_LETTERS) -> int:
    """How many of these have room, from the first on. The first one always has."""
    used = 0
    for number, text in enumerate(texts[:most]):
        used += len(text)
        if number and letters is not None and used > letters:
            return number
    return min(len(texts), most)


def overflow_index(lessons: Sequence[object], shown: int) -> str:
    """One line naming each lesson that fit the selection but did not fit this page."""
    entries = []
    for lesson in lessons[shown:]:
        lesson_id = str(getattr(lesson, "id", ""))
        sentence = str(getattr(lesson, "sentence", ""))
        first_words = " ".join(sentence.split()[:8])
        entries.append(f"{lesson_id}: {first_words}")
    return "More lessons: " + "; ".join(entries) if entries else ""


def fitting_line(counts: Counts, shown: int, more: str = "") -> str:
    """`more`: how the others are seen."""
    begins = f"{counts.fit} of {counts.all_of_them} {'fits' if counts.fit == 1 else 'fit'} this work"
    return _first_line(begins, counts, shown, more or f"add --limit {quoted(str(counts.fit))}, or say more of the work")


def listed_line(counts: Counts, shown: int) -> str:
    """Nobody said what the work is."""
    return _first_line(counts.all_of_them, counts, shown, f"add --limit {quoted(str(counts.fit))}, or say what the work is about")


def never_shown_line(counts: Counts, shown: int, since: str) -> str:
    begins = f"{counts.fit} of {counts.all_of_them} {_was(counts.fit)} not shown on this computer since {since}"
    return _first_line(begins, counts, shown, f"add --limit {quoted(str(counts.fit))}")


def _first_line(begins: str, counts: Counts, shown: int, more: str) -> str:
    if hidden := counts.fit - shown:
        begins += f"; {shown} shown whole, {hidden} {'is' if hidden == 1 else 'are'} NOT shown: {more}"
    elif shown:
        begins += f", {({1: '', 2: 'both '}).get(shown, 'all ')}shown whole"
    if counts.overruled:
        begins += f"; {counts.overruled} more {_was(counts.overruled)} overruled"
    return f"{begins}." + (f" Notes, not orders; those without a mark are {UNCHECKED}: nobody checked them." if shown else "")


def nothing_fits(counts: Counts, alone: Iterable[tuple[str, int]], every: str) -> list[str]:
    """`alone`: words of the work that stand in lessons, and in how many. `every`: the command that shows all."""
    said = f"0 of {counts.all_of_them} fit this. It is a search by words and names of files, no proof that there is none."
    if counts.overruled:
        said += f" {counts.overruled} that would fit {_was(counts.overruled)} overruled."
    words = ", ".join(f"{word} {number}" for word, number in alone)
    return [said, f"{f'Alone: {words}. Ask with one of them or with other words' if words else 'Ask with other words'}; all of them: {every}"]


def not_compared(why: str, commands: Sequence[str], shell: str = "") -> list[str]:
    """Beside "none fits". Names and words are compared on every computer, commits only where the clone is registered: nobody takes the one for the other."""
    said = f"NOT compared: the files of lessons with later commits, because {why}. Names of files and words were compared."
    return [f"{said} To register it{shell}:" if commands else said, *commands]


def not_read(place: str, why: str, lessons: int) -> str:
    return f"NOT read: {place}: {why}; {'its 1 lesson is' if lessons == 1 else f'its {lessons} lessons are' if lessons else 'its lessons are'} not among these."


def left_out(place: str, lines: Sequence[int], index: str) -> str:
    """What stands there like a lesson and is not among them. `index`: the command that says why."""
    named, rest = ", ".join(map(str, lines[:MOST_LINES])), len(lines) - MOST_LINES
    more = f" and {rest} more" if rest > 0 else ""
    return f"NOT read: {place}, line{'' if len(lines) == 1 else 's'} {named}{more}: {index} says why."


def original(place: str, lesson_id: str, mark: str = "", held_by: str = "") -> str:
    """The line below a lesson: where it stands, who stands behind it, and the skill that has it too."""
    held = f"; also in the skill or rule `{on_one_line(held_by)}`: open it for this work" if held_by else ""
    return f"  original: {on_one_line(place)} ({lesson_id}){f' {mark}' if mark else ''}{held}"


def an_ai_proposes(sentence: str, lesson_id: str) -> str:
    """Below a lesson of the user that an AI wants to overrule. Whoever reads one of the two reads the other."""
    return f"  the user's; an AI proposes instead: {sentence} ({lesson_id})"


def only_proposed(sentence: str, lesson_id: str) -> str:
    """Below the proposal. `sentence`: the lesson that holds until the user says something else, "" when it is not among those that were read."""
    return f"  only a proposal of an AI. In force is the user's: {sentence or 'a lesson that is not shown here'} ({lesson_id})"


def not_loaded_line(missing: Mapping[str, int], places: Sequence[str], projects: Sequence[str], register: str) -> str:
    """`missing`: the names of the marks and how many lessons carry each. It is a search by names, so it says where it looked, and what it does not
    see. `register`: the command that makes one more project known."""
    number = sum(missing.values())
    looked = ", ".join(places) + (f" and in {many(len(projects), 'project')} ({_first(projects)})" if projects else "")
    return (f"{many(number, 'lesson')} {'is' if number == 1 else 'are'} marked as held in a skill or rule that no AI tool was found to load: "
            f"{_first([f'`{name}` ({count})' for name, count in missing.items()])}. Where it is not loaded, nobody reads the lesson there: install the skill, or "
            f"correct the mark `held by:` (`반영:`) in the file. Looked at the names in {looked}; what only another project loads is not seen until it is "
            f"registered: {register}")


def _first(names: Sequence[str]) -> str:
    more = len(names) - MOST_LINES
    return ", ".join(names[:MOST_LINES]) + (f" and {more} more" if more > 0 else "")


def open_doubles_line(count: str, index: str) -> str:
    """Nobody takes two that say the same for two lessons. `index`: the command that shows them side by side."""
    return f"open doubles: {count}. The same lesson stands in a line of a day and in a registered file, and both are shown; {index} names them side by side"


def as_it_stands(text: str) -> str:
    """The words of an original with their line ends. What would steer a terminal is shown as a sign that something is there."""
    return "".join("\N{REPLACEMENT CHARACTER}" if c < " " and c not in "\t\n" or "\x7f" <= c < "\xa0" else c for c in text.replace("\r\n", "\n"))
