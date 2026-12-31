"""Lessons that stand twice: in a line of a day, and in a registered file. Neither is hidden for it.

Whoever works with both makes one of them, and an open double is told until somebody has. No row says which these are: it is seen in their
words, so a double ends by itself when one of the two is changed or taken out.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from gungye_wiki.domain.lesson_files import Lesson, said_id
from gungye_wiki.domain.log_lessons import Compared, files_of, instruction_difference, instruction_words, nearly_alike, project_words
from gungye_wiki.domain.log_lines import PERSON

MOST_COMPARED = 400_000  # pairs of texts. What others wrote decides how many there are
# What a line says of itself, or what is compared by itself. Any other field is something that the lesson of the file does not say.
_PLAIN = frozenset(("day", "learned_on", "line_id", "project", "happened", "next_time", "applies_when", "files", "by", "sessions"))


@dataclass(frozen=True)
class Double:
    line: str  # the row of the line
    lesson: str  # the row of the lesson in the file
    same: bool  # the same sentence, however it is spaced; else nearly the same words


@dataclass(frozen=True)
class Doubles:
    found: tuple[Double, ...] = ()
    all_compared: bool = True  # False: there may be more with nearly the same words

    @property
    def count(self) -> str:
        """How many, as it is told; "" when there is none."""
        return "" if not self.found else f"{len(self.found)}" if self.all_compared else f"at least {len(self.found)}"


def _words(text: str) -> str:
    """Its words alone, each between two spaces, so that `late` is not found in `later`."""
    return f" {' '.join(''.join(c if c.isalnum() else ' ' for c in text.casefold()).split())} "


def _says(there: str, text: str) -> bool:
    return (words := _words(text)).isspace() or words in there


def is_filled_in(when: str, project: str, sentence: str) -> bool:
    """Whether a program wrote this occasion because nobody named one: the project again, or how the sentence begins, cut anywhere."""
    words = _words(when)
    return words in (" ", "  ", _words(project)) or _words(sentence).startswith(words.rstrip())


def only_in_the_line(attrs: Mapping[str, Any], lesson: Lesson, hanging: Collection[str] = ()) -> tuple[str, ...]:
    """What the line says and the lesson does not, and so is lost with the line. `hanging`: what else is tied to its row.

    The day of the line alone is none: a copy was made on some day. The day that somebody wrote into it is.
    """
    there, when = _words(lesson.raw), str(attrs.get("applies_when") or "")
    found = (
        ("other words", said_id(str(attrs.get("next_time") or "")) != said_id(lesson.sentence)),
        ("its reason", not _says(there, str(attrs.get("happened") or ""))),
        ("files", not set(files_of(attrs)) <= set(lesson.files)),
        ("when", not (all(_says(there, part) for part in when.split(",")) or is_filled_in(when, str(attrs.get("project") or ""), lesson.sentence))),
        ("its day", attrs.get("learned_on") not in (None, attrs.get("day"), lesson.day)),
        ("by: person", attrs.get("by") == PERSON and not lesson.by_user),
    )
    return (*(name for name, missing in found if missing), *sorted({*hanging, *(name for name, value in attrs.items() if value and name not in _PLAIN)}))


def _holds_for(lesson: Lesson, attrs: Mapping[str, Any]) -> bool:
    return lesson.project in ("", str(attrs.get("project") or ""))


def _same_event(lesson: Lesson, attrs: Mapping[str, Any]) -> bool:
    return bool(attrs.get("happened")) and _says(_words(lesson.raw), str(attrs["happened"]))


def twins(lines: Mapping[str, Mapping[str, Any]], lessons: Mapping[str, Lesson]) -> dict[str, str]:
    """Row of a line -> row of the lesson with the same sentence. `lines`: the fields of each row.

    One that holds for the project of the line comes first. One of another project is its twin only when it tells of the same event: then one
    of the two was copied, under another name of the project.
    """
    there: dict[str, list[str]] = defaultdict(list)
    for name, lesson in lessons.items():
        there[said_id(lesson.sentence)].append(name)
    found = {}
    for line, attrs in lines.items():
        says = str(attrs.get("next_time") or "")
        same = [one for one in there.get(said_id(says), ()) if _holds_for(lessons[one], attrs) or _same_event(lessons[one], attrs)] if says else []
        if same:
            found[line] = min(same, key=lambda one: (
                not _holds_for(lessons[one], attrs), bool(lessons[one].overruled_by), not lessons[one].project, one))
    return found


def doubles(lines: Mapping[str, Mapping[str, Any]], lessons: Mapping[str, Lesson]) -> Doubles:
    """Those that nobody has made one yet. Two that both do not hold any more are left alone."""
    same = twins(lines, lessons)
    found = [Double(line, one, True) for line, one in same.items() if not (lessons[one].overruled_by and lines[line].get("corrected_by"))]
    by_signs: dict[tuple[tuple[str, ...], ...], list[tuple[Compared, str]]] = defaultdict(list)
    for name, lesson in lessons.items():
        if not lesson.overruled_by:
            text = Compared.of(f"{lesson.why} -> {lesson.sentence}")
            by_signs[text.signs].append((text, name))
    steps, whole = 0, True
    for line, attrs in lines.items():
        if line in same or attrs.get("corrected_by") or not attrs.get("next_time"):
            continue
        text = Compared.of(f"{attrs.get('happened')} -> {attrs['next_time']}")
        beside = by_signs.get(text.signs, ())
        steps += len(beside)
        if steps > MOST_COMPARED:
            whole = False
            break
        if near := next((one for other, one in beside if _holds_for(lessons[one], attrs) and nearly_alike(text, other)), None):
            found.append(Double(line, near, False))
    return Doubles(tuple(sorted(found, key=lambda one: one.line)), whole)


@dataclass(frozen=True)
class Instruction:
    skill: str
    line: int
    text: str


@dataclass(frozen=True)
class Candidate:
    topic: str
    count: int
    lessons: tuple[str, ...]
    skill: str


@dataclass(frozen=True)
class LessonAudit:
    conflicts: tuple[tuple[str, str, str], ...]
    duplicates: tuple[tuple[str, str], ...]
    scope: tuple[str, ...]
    candidates: tuple[Candidate, ...]
    complete: bool


def audit_lessons(lessons: Collection[Lesson], skills: Collection[Instruction], *, min_count: int = 3) -> LessonAudit:
    active = sorted((one for one in lessons if not one.overruled_by), key=lambda one: (one.id, one.project, one.sentence))
    conflicts, duplicates, scoped = [], [], set[str]()
    buckets: dict[str, dict[str, Lesson]] = defaultdict(dict)
    compared = 0
    for index, one in enumerate(active):
        if not one.project and (one.files or project_words(one.sentence)):
            scoped.add(one.id)
        topics = [*one.files, " ".join(sorted(instruction_words(one.sentence)))]
        for topic in filter(None, topics):
            buckets[topic][one.id] = one
        for line in skills:
            if compared >= MOST_COMPARED:
                break
            compared += 1
            kind = instruction_difference(line.text, one.sentence)
            if kind in ("contradiction", "redundancy"):
                conflicts.append((f"{line.skill}:{line.line}", one.id, kind))
        for at in range(index):
            if compared >= MOST_COMPARED:
                break
            compared += 1
            other = active[at]
            if one.id != other.id and (not one.project or not other.project or one.project == other.project):
                if instruction_difference(other.sentence, one.sentence) == "redundancy":
                    duplicates.append((other.id, one.id))
    skill_words: dict[str, set[str]] = defaultdict(set)
    for line in skills:
        skill_words[line.skill].update(instruction_words(line.skill.replace("-", " ") + " " + line.text))
    candidates = [_candidate(topic, lessons, skill_words) for topic, lessons in buckets.items() if len(lessons) >= min_count]
    return LessonAudit(tuple(sorted(set(conflicts))), tuple(sorted(set(duplicates))), tuple(sorted(scoped)),
                       tuple(sorted(candidates, key=lambda one: (-one.count, one.topic))), compared < MOST_COMPARED)


def _candidate(topic: str, lessons: Mapping[str, Lesson], skills: Mapping[str, set[str]]) -> Candidate:
    words = instruction_words(topic + " " + " ".join(one.sentence for one in lessons.values()))
    scored = sorted(((-len(words & terms), name) for name, terms in skills.items()))
    name = scored[0][1] if scored and scored[0][0] <= -2 else ""
    return Candidate(topic, len(lessons), tuple(sorted(lessons)), name)
