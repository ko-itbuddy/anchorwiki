"""Lessons that stand in a line of a day and in a registered file too: shown side by side, and made one. Until then both are shown and counted.

A lesson of a project with a registered file stands there alone. With the yes of a person the copies go from the log, text and row, and what stood
only in the log moves into the file. Whatever else a line says more is left to whoever reads both.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.ai_skills import loaded_by_ai_tools
from gungye_wiki.adapters.lesson_folder import LessonFolder
from gungye_wiki.adapters.program import as_commands_for
from gungye_wiki.adapters.vcs.trust import shown, spelled
from gungye_wiki.application.lesson_doubles_uc import ALL, OF_A_FILE, Beside, hanging, open_doubles
from gungye_wiki.application.lesson_index_uc import LessonsIndexed
from gungye_wiki.application.lesson_write_uc import New
from gungye_wiki.application.log_add_uc import all_lines
from gungye_wiki.application.log_index_uc import CannotIndex
from gungye_wiki.application.log_take_out_uc import take_lines_out
from gungye_wiki.application.removal_uc import delete_rows
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.lesson_doubles import Doubles, only_in_the_line
from gungye_wiki.domain.lesson_files import LESSONS, Lesson, WrongLesson, held_by_none_of, read_lessons
from gungye_wiki.domain.lesson_page import as_it_stands, many, not_loaded_line, open_doubles_line
from gungye_wiki.domain.log_lines import LESSON, Line, read_day
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.personal_data import find_personal
from gungye_wiki.domain.refuted import refuted_rows
from gungye_wiki.domain.removal import DELETED
from gungye_wiki.domain.shell_words import in_powershell, quoted
from gungye_wiki.domain.source_state import is_read
from gungye_wiki.domain.writer_rules import attrs_of
from scripts._log_learn import THE_WORK, Places, moved
from scripts._log_lessons import from_home
from scripts._log_shared import ROOT, command, settings_of, sources_of_lessons
from scripts._wiring import KBContext

MOST_BESIDE = 10  # shown side by side at once; the others are counted, and come when these are done
MOST_LETTERS = 2_000  # of one lesson


def _by_row(ctx: KBContext, files: Iterable[tuple[str, bytes]], source: str, project: str) -> dict[str, Lesson]:
    """The lessons of these files by the row that each one gets. One that an index leaves out for what it holds is not among them."""
    found: dict[str, Lesson] = {}
    for name, data in files:
        for lesson in read_lessons(data, place=name, project=project).lessons:
            row = f"{OF_A_FILE}{source}.{lesson.id}"
            if (row not in found or found[row].day < lesson.day) and not find_personal(lesson.raw, ctx.cfg.personal.patterns):
                found[row] = lesson
    return found


# ---- before and after the yes -------------------------------------------------------------------


@dataclass(frozen=True)
class Going:
    """A line of a day whose lesson stands in the file, or will: `raw` is how it stands there."""

    line: Line
    raw: str


@dataclass(frozen=True)
class Plan:
    """What the yes of a person changes in the log beside the place itself."""

    project: str = ""  # of the file, "" = for every project
    copies: tuple[Going, ...] = ()
    moving: tuple[Going, ...] = ()
    lessons: tuple[Lesson, ...] = ()  # what is written into the file for those that move
    stay: tuple[tuple[Line, str], ...] = ()  # and why

    @property
    def going(self) -> tuple[Going, ...]:
        return self.copies + self.moving


def plan_for(ctx: KBContext, place: Path, source: str, project: str, gone: Collection[str]) -> Plan:
    """Compared with a place where nobody may have said yes yet. `gone`: lines that are in no day any more."""
    try:
        lessons = _by_row(ctx, LessonFolder(Path(ctx.kb_dir)).before_a_yes(place), source, project)
    except OSError:  # the index after the yes tells it
        return Plan()
    lines = {
        line.node: line for line in all_lines(ctx.fs, ctx.codec, ctx.pack, str(ctx.kb_dir), str(ctx.dump_dir)) if line.type == LESSON and line.line_id}
    with ctx.codec.look(str(ctx.dump_dir)) as seen:
        rows = seen.everything()
        beside, found = open_doubles(rows, lessons, seen.deletions().keys(), gone)
        copies = tuple(Going(lines[one.line], one.raw) for one in beside if one.only_a_copy and one.line in lines)
        named, wrong = {one.line for one in found.found}, refuted_rows(rows)
        alone = {
            node: attrs_of(row) for node, line in lines.items()
            if node not in named and line.project == (project or ALL) and f"node:{node}" not in wrong and (row := rows.get("node", (node,)))}
        tied = hanging(rows, alone)
    known, moving, stay = {one.id for one in lessons.values()}, list[Going](), list[tuple[Line, str]]()
    new: dict[str, Lesson] = {}
    for node, attrs in alone.items():
        try:
            if tied[node]:
                raise WrongLesson(f"a file has no place for what is tied to it: {', '.join(sorted(tied[node]))}")
            lesson = moved(lines[node])
            if lesson.id in known or find_personal(lesson.raw, ctx.cfg.personal.patterns):
                raise WrongLesson("the lesson was taken out of the file, or it holds what belongs in no file")
            if only_in_the_line(attrs, there := new.setdefault(lesson.id, lesson)):
                raise WrongLesson("another line says the same for another reason")
            moving.append(Going(lines[node], there.raw))
        except WrongLesson as exc:
            stay.append((lines[node], str(exc)))
    return Plan(project, copies, tuple(moving), tuple(new.values()), tuple(stay))


def _weight(lines: Iterable[Going]) -> str:
    size = sum(len(one.line.text.encode("utf-8")) + 1 for one in lines)
    return f"{size / 1000:.0f} KB" if size >= 1000 else f"{size} bytes"


def _at(line: Line) -> str:
    return f"{line.doc}:{line.number} (^{line.line_id})"


def in_the_question(plan: Plan, pushed: bool) -> str:
    """What a person agrees to beside the place itself. The lessons that go into the file are shown whole, also a long list of them. `pushed`:
    whoever reads the repository of the file will read them."""
    said = ""
    if plan.going:
        days = ", ".join(f"{doc.removesuffix('.md')}: {number}" for doc, number in sorted(Counter(one.line.doc for one in plan.going).items()))
        said += (
            f"\n일지에서 교훈 {len(plan.going)}줄({_weight(plan.going)})이 빠집니다. 빠지기 전의 일지는 위키의 .state 폴더에 남깁니다.\n"
            f"{many(len(plan.going), 'line')} with lessons ({_weight(plan.going)}) {'goes' if len(plan.going) == 1 else 'go'} from the log; the days as they were are kept in .state of the wiki ({days}).\n")
    if plan.copies:
        said += f"\n{len(plan.copies)}줄은 이 파일에 이미 있는 교훈입니다. {many(len(plan.copies), 'line')} only {'says' if len(plan.copies) == 1 else 'say'} what stands in the file already"
        said += ".\n" if len(plan.copies) > MOST_BESIDE else ":\n" + "".join(f"  {_at(one.line)} {spelled(one.line.text)}\n" for one in plan.copies)
        if other := Counter(one.line.project for one in plan.copies if plan.project and one.line.project != plan.project):
            names = ", ".join(f"{name} {number}" for name, number in sorted(other.items()))
            said += f"다른 프로젝트 이름으로 적힌 줄도 있습니다. Some carry another project; from now on they are lessons of {spelled(plan.project)}: {spelled(names)}\n"
    if plan.lessons:
        said += (
            f"\n일지에만 있던 교훈 {len(plan.lessons)}개는 이 파일로 옮깁니다{'. push하면 그 저장소에 올라갑니다' if pushed else ''}. "
            f"{many(len(plan.lessons), 'lesson')} that stood only in the log {'moves' if len(plan.lessons) == 1 else 'move'} into this file{', and will go to that repository with a push' if pushed else ''}:\n"
            + "".join(f"  {spelled(row)}\n" for one in plan.lessons for row in one.raw.splitlines()))
    if plan.stay:
        said += "\n일지에 그대로 두는 교훈입니다. These stay in the log:\n" + "".join(f"  {_at(line)}: {why}\n" for line, why in plan.stay)
    return said


def move_into_the_file(ctx: KBContext, plan: Plan, source: str) -> int:
    """Writes what stood only in the log; the lessons of one day at a time. Returns how many. What cannot be written stays in the log."""
    if not plan.lessons:
        return 0
    places, written = Places(ctx), 0
    for _, of_a_day in groupby(sorted(plan.lessons, key=lambda one: one.day), key=lambda one: one.day):
        given = [New(one) for one in of_a_day]
        try:
            if at := places.named(source):
                written += len(places.write(at, given))
        except (CannotIndex, WrongLesson, OSError) as exc:
            print(f"WARN log: {many(len(given), 'lesson')} stay in the log: {shown(exc, 400)}")
    return written


def take_out(ctx: KBContext, plan: Plan, source: str, found: LessonsIndexed) -> bool:
    """Takes the lines that a person agreed to out of the days, and then their rows, as far as the file says all of each one by now."""
    now = {one.line: one.raw for one in found.doubles if one.only_a_copy}
    agreed = {one.line.node: one for one in plan.going if now.get(one.line.node) == one.raw}
    done = take_lines_out(
        ctx.fs, ctx.codec, ctx.pack, kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), going={node: one.line.text for node, one in agreed.items()})
    for doc in done.changed:
        print(f"WARN log: {doc} was changed meanwhile, so nothing was taken out of it")
    if not done.lines:
        return False
    removed = delete_rows(
        ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.clock, [f"node:{line.node}" for line in done.lines], reason=_taken_reason(source), apply=True)
    if not removed.ok:  # the index names each one, with the command
        print(f"WARN log: the rows of these lines stay: {shown(removed.error, 400)}")
    went = [agreed[line.node] for line in done.lines]
    print(f"ok log files: {many(len(went), 'line')} ({_weight(went)}) went from the log, their lessons stand in {shown(source)}; "
          f"the days as they were: {from_home(Path(done.kept_in))}")
    return True


def _reason(source: str) -> str:
    return f"the same lesson stands in {source}"


def _taken_reason(source: str) -> str:
    """Of a line whose text has gone out of its day too."""
    return f"its lesson stands in {source} alone"


def tell_what_went_for(ctx: KBContext, source: str, kb: str) -> None:
    """The lines that went because their lesson stands in this file, which is read no more: without them nobody is shown it."""
    with ctx.codec.look(str(ctx.dump_dir)) as seen:
        known, said = seen.deletions(), _reason(source)
        why = {key: str(known.entries[key][-1].line["reason"]) for key in known.keys() if known.status(key) == DELETED}
    keys = sorted(key for key, reason in why.items() if reason == said or reason.startswith(f"{said} ("))
    if keys:
        all_of_them = " ".join(quoted(key) for key in keys)
        print(as_commands_for(ROOT, (
            f"note {many(len(keys), 'line')} of the log had been deleted, because the same lesson stands there. To show them again{in_powershell(*keys)}: "
            f"uv run scripts/restore.py {all_of_them} --apply --kb {quoted(kb)}")))
    if taken := sorted(key for key, reason in why.items() if reason == _taken_reason(source)):
        taken_q = " ".join(quoted(key) for key in taken)
        there = "".join(f"  {from_home(day)}: {', '.join(f'^{one}' for one in lines)}\n" for day, lines in _days_with(ctx, taken))
        print(as_commands_for(ROOT, (
            f"note {many(len(taken), 'line')} went out of the days of the log when this file was registered, and their lessons stand in the file alone. "
            "To have them in the log again, put each one back into its day first. "
            + (f"The days as they were, with the ids of these lines:\n{there}" if there else "The git history of the log has the days as they were.\n")
            + f"Then{in_powershell(*taken)}: uv run scripts/restore.py {taken_q} --apply --kb {quoted(kb)}")))


def _days_with(ctx: KBContext, keys: Collection[str]) -> list[tuple[Path, list[str]]]:
    """The days that were kept as they were before lines went out of them, each with those of these lines that stand in it."""
    found = []
    for day in sorted((Path(ctx.kb_dir) / ".state").glob("log-before-*/*.md")):
        lines = [line.line_id for line in read_day(day.name, day.read_text(encoding="utf-8")).lines if f"node:{line.node}" in keys]
        if lines:
            found.append((day, lines))
    return found


# ---- open work ----------------------------------------------------------------------------------


def tell_beside(ctx: KBContext, doubles: Sequence[Beside], counted: Doubles, kb: str) -> None:
    """Each line of the log beside the lesson of the file, and what to do about the two. `kb`: how another script is told which log this is."""
    if not doubles:
        return
    print(f"open doubles: {counted.count}. Each lesson stands in a line of a day and in a registered file; both are shown and counted until somebody makes them one.")
    for source, number in sorted(Counter(one.source for one in doubles if one.only_a_copy).items()):
        _tell_the_one_yes(ctx, source, number)
    for number, one in enumerate(doubles[:MOST_BESIDE], start=1):
        print(as_it_stands("\n".join((
            f"{number}. {one.at} (^{one.line_id}) {shown(one.text, MOST_LETTERS)}",
            f"   {shown(one.source)} {shown(one.stands, 1000)} ({one.lesson_id})",
            *(f"   {line}" for line in one.raw[:MOST_LETTERS].splitlines()),
            *(f"   {line}" for line in _what_to_do(ctx, one, kb))))))
    if (more := len(doubles) - MOST_BESIDE) > 0:
        print(f"{more} more are named when these are done.")


def _tell_the_one_yes(ctx: KBContext, source: str, number: int) -> None:
    raw = next(one for one in sources_of_lessons(ctx) if one["name"] == source)
    place = resolve_source(raw, str(ctx.kb_dir), ctx.fs).location
    print(f"{many(number, 'line')} of them {'says' if number == 1 else 'say'} nothing more than {shown(source)}. One yes of the user in a terminal window takes "
          f"all of these out{in_powershell(place)}:\n{command(ctx.named, 'files', 'add', place, '--project', _project_of(raw) or ALL)}")


def _what_to_do(ctx: KBContext, one: Beside, kb: str) -> list[str]:
    """Each command stands in a line of its own, to be pasted."""
    key, why = f"node:{one.line}", f"{_reason(one.source)} ({one.lesson_id})"
    how = in_powershell(key, why)
    out = as_commands_for(ROOT, f"  uv run scripts/delete.py {quoted(key)} --reason {quoted(why)} --apply --kb {quoted(kb)}")
    if one.only_a_copy:
        return [f"The line says nothing more. Take it out{how}:", out]
    if "other words" not in one.more:
        return [f"Only the line says: {', '.join(one.more)}. Write that into the lesson of the file, where it is missing, and then take the line out{how}:", out]
    merge = command(
        ctx.named, "learn", "<what happened>", "<both in one sentence>", "--project", one.project, "--when", one.when or THE_WORK,
        *(["--files", ",".join(one.files)] if one.files else []), "--corrects", one.lesson_id)
    return [f"Nearly the same words. Write one lesson of the two into the file, and then take the line out{how}:", f"  {merge}", out,
            "Where they are two lessons, say one of them in other words."]


# ---- check --------------------------------------------------------------------------------------


def notes_of_check(ctx: KBContext, rows: Rows, deleted: Collection[str]) -> list[str]:
    """What the checks do not fail for: lessons of files that a person took out, lessons that stand twice, and marks of skills that nobody loads here."""
    sources = [raw for raw in own_sources(rows.table("source")) if raw["kind"] == LESSONS]
    if not sources:
        return []
    ids = [str(node["id"]) for node in rows.table("node") if node["type"] == LESSON]
    kept = {str(raw["name"]): sum(one.startswith(f"{OF_A_FILE}{raw['name']}.") for one in ids) for raw in sources if not is_read(raw)}
    notes, names = [], sorted(name for name, number in kept.items() if number)
    if names:
        files = "a file that is" if len(names) == 1 else f"{len(names)} files that are"
        notes.append(f"{many(sum(kept.values()), 'lesson')} of {files} no longer read ({', '.join(map(shown, names))}); the rows and their reviews stay")
    lessons: dict[str, Lesson] = {}
    for raw in filter(is_read, sources):
        lessons |= _by_row(ctx, _readable(ctx, raw), str(raw["name"]), _project_of(raw))
    _, counted = open_doubles(rows, lessons, deleted)
    if counted.found:
        notes.append(open_doubles_line(counted.count, command(str(ctx.kb_dir), "index")))
    if any(one.held_by for one in lessons.values()):
        notes += _held_by_what_nobody_loads(ctx, [raw for raw in sources if is_read(raw)], lessons.values())
    return notes


def _held_by_what_nobody_loads(ctx: KBContext, sources: Iterable[Mapping[str, Any]], lessons: Iterable[Lesson]) -> list[str]:
    known = [Path(resolve_source(raw, str(ctx.kb_dir), ctx.fs).location) for raw in sources] + [Path(repo.folder) for repo in settings_of(ctx).repos]
    loaded = loaded_by_ai_tools(known)
    missing = held_by_none_of(loaded.names, lessons)
    if not loaded.places or not missing:  # without a skill or rule in the home folder there is no AI tool here to say it of
        return []
    return [not_loaded_line(
        {shown(name): number for name, number in missing.most_common()}, [from_home(place) for place in loaded.places],
        [from_home(place) for place in loaded.projects], command(str(ctx.kb_dir), "repos", "add", "<folder>"))]


def _project_of(raw: Mapping[str, Any]) -> str:
    return str(json.loads(str(raw["settings_json"] or "{}")).get("project") or "")


def _readable(ctx: KBContext, raw: Mapping[str, Any]) -> list[tuple[str, bytes]]:
    """What can be read of a source. The checks of the evidence say what cannot."""
    folder, src, found = LessonFolder(Path(ctx.kb_dir)), resolve_source(raw, str(ctx.kb_dir), ctx.fs), []
    try:
        names = folder.list_files(src)
    except OSError:
        return []
    for name in names:
        try:
            found.append((name, folder.read(src, name)))
        except OSError:
            continue
    return found
