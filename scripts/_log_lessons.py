"""`log.py lessons`: what was learned about the work at hand. Each lesson is shown whole, as it stands in its file at this moment.

The rows say which lessons count: a refuted or deleted one is never shown, and a line of a day that says something else by now is named without
its words. The words come from the originals.
"""

from __future__ import annotations

import functools
import json
import os
import shlex
import sys
import unicodedata
from collections.abc import Collection, Iterable, Mapping, Sequence
from argparse import Namespace
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from difflib import unified_diff
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.ai_skills import SkillSource, rule_sources, skill_sources, skills_kept_out
from gungye_wiki.domain.skill_provenance import promotion_is_present
from gungye_wiki.adapters.lesson_folder import NOT_HERE, LessonFolder
from gungye_wiki.adapters.lessons_shown import note_shown, shown_lately
from gungye_wiki.adapters.own_log import ApartLog, OwnLog, OwnRepo, read_own_log
from gungye_wiki.adapters.peers import read_identity, read_list
from gungye_wiki.adapters.store.first import RowsFirst
from gungye_wiki.adapters.system.home_place import expanded_path, under_home, user_home
from gungye_wiki.adapters.system.processes import sync_skillshare
from gungye_wiki.adapters.vcs.own_clone import changed_since, top_of
from gungye_wiki.adapters.vcs.push_hook import checkout_of
from gungye_wiki.adapters.vcs.questions import linked_folders
from gungye_wiki.adapters.vcs.source_files import sha256_text
from gungye_wiki.adapters.vcs.trust import may_read, shown
from gungye_wiki.application.lesson_doubles_uc import OF_A_FILE, OF_A_LINE
from gungye_wiki.application.log_index_uc import CannotIndex
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.application.view_uc import CheckedView
from gungye_wiki.domain.answer_schema import grade_badge
from gungye_wiki.domain.lesson_doubles import Doubles, doubles, twins
from gungye_wiki.domain.lesson_files import LESSONS, Lesson, read_lessons
from gungye_wiki.domain.lesson_fit import alone, fitting, holding
from gungye_wiki.domain.lesson_page import (
    MOST_LETTERS,
    MOST_SHOWN,
    Counts,
    an_ai_proposes,
    as_it_stands,
    fitting_line,
    left_out,
    listed_line,
    never_shown_line,
    not_compared,
    not_read,
    nothing_fits,
    overflow_index,
    only_proposed,
    open_doubles_line,
    original,
    with_room,
)
from gungye_wiki.domain.log_lessons import Lessons, clusters, files_of, project_words, render_clusters
from gungye_wiki.domain.log_lines import PERSON
from gungye_wiki.domain.model import Anchor, Locator, SourceUnreachableError, StoreUnreadableError
from gungye_wiki.domain.pack_schema import NO_PACK
from gungye_wiki.domain.personal_data import find_personal
from gungye_wiki.domain.redaction import find_values
from gungye_wiki.domain.shell_words import in_powershell
from gungye_wiki.domain.source_state import is_read
from scripts._log_shared import checked_view, command, rows_of, settings_of, sources_of_lessons
from scripts._wiring import KBContext, make_codec, make_evidence_adapters

EVERY = 1_000_000  # `--all`: as many as there are
FOLDER = "<folder>"  # in a printed command, where nothing says which one it is


@dataclass(frozen=True)
class Asked:
    """What the work is about. Without words and files all lessons of the project are meant, or all that there are."""

    words: str = ""
    files: tuple[str, ...] = ()
    project: str = ""
    limit: int | None = None  # None = as many as have room
    never_shown: bool = False
    every: bool = False
    without: tuple[str, ...] = ()  # ids of lessons that were just written: whoever wrote them knows them

    @property
    def names_work(self) -> bool:
        return bool(self.words or self.files)


@dataclass
class _Known:
    """The lessons of this log. The id of one in a file is its own, and that of a line of a day is the id of its row."""

    lines: Lessons  # the rows of the days
    lessons: list[Lesson] = field(default_factory=list)
    changed: list[Lesson] = field(default_factory=list)  # lines that say something else by now, as the rows still have them
    marks: dict[tuple[str, str], str] = field(default_factory=dict)  # (place, id) -> who stands behind it
    not_read: list[str] = field(default_factory=list)
    doubles: Doubles = Doubles()


def _by_no_person(fact: Mapping[str, Any]) -> bool:
    return fact.get("confidence") == "heuristic" or fact.get("confidence") == "confirmed" and fact.get("confirmed_by") != PERSON


def _mark(fact: Mapping[str, Any]) -> str:
    return "" if fact.get("confidence") == "heuristic" else f"`{grade_badge(fact)}`"


def from_home(place: Path) -> str:
    home = user_home()
    found = under_home(place, home)
    return shown(f"~/{found.relative_to(home.resolve()).as_posix()}" if found else place, 1000)


# ---- what there is ------------------------------------------------------------------------------


def _read(ctx: KBContext, view: CheckedView, log_folder: Path) -> _Known:
    rows = rows_of(view.full)
    there = rows.nodes(rows.holding("learned_on"))
    now = there.keys() & rows_of(view.current).holding("learned_on").keys()
    view.by_person.read(f"node:{one}" for one in now)
    facts = {one: {**there[one], "confirmed_by": PERSON if f"node:{one}" in view.by_person else "model"} for one in now}
    lines = {one: row["attrs"] for one, row in there.items() if one.startswith(OF_A_LINE)}
    current = {one: facts[one] for one in lines if one in facts}
    proposed = {}
    for new, old in rows.corrections(lines):
        if new not in current or old not in current or f"node:{new}" in view.refuted:
            continue
        if _by_no_person(current[new]):
            if lines[old].get("corrected_by") != new:
                proposed[new] = old
        elif not _newer(lines[old], view):
            lines[old] = {**lines[old], "corrected_by": new}
    known = _Known(Lessons(current, lines, proposed))
    for raw in sources_of_lessons(ctx):
        if is_read(raw):
            _read_source(ctx, view, raw, {one: row["attrs"] for one, row in there.items() if one.startswith(f"{OF_A_FILE}{raw['name']}.")}, facts, known)
    in_files = {f"{one.place} {one.id}": one for one in known.lessons}
    here = {one: lines[one] for one in current}
    known.doubles, twin = doubles(here, in_files), twins(here, in_files)
    # Of two that say the same, neither holds any more when one of them is overruled.
    wrong = {other: newer for one, other in twin.items() if (newer := _newer(lines[one], view))}
    known.lessons = [
        replace(one, overruled_by=(wrong[at],)) if at in wrong and not one.overruled_by else one for at, one in in_files.items()]
    for one in sorted(lines):
        lesson = _as_lesson(one, known.lines, log_folder, view)
        if one in twin and not lesson.overruled_by:
            lesson = replace(lesson, overruled_by=in_files[twin[one]].overruled_by)
        (known.changed if one not in facts else known.lessons).append(lesson)
        if one in facts:
            known.marks[lesson.place, one] = _mark(facts[one])
    return known


def _newer(attrs: Mapping[str, Any], view: CheckedView) -> str:
    """The line that corrects this one, "" when none does. A refuted one does not, also before the next index says so."""
    newer = str(attrs.get("corrected_by") or "")
    return "" if newer and f"node:{newer}" in view.refuted else newer


def _as_lesson(node: str, lines: Lessons, log_folder: Path, view: CheckedView) -> Lesson:
    """A line of a day, to be compared. A correction that nobody confirmed gives its place to the line that it wants to correct."""
    attrs = lines.attrs[node]
    behind = [lines.proposed.get(node, ""), _newer(attrs, view)]
    day = node.removeprefix(OF_A_LINE).rpartition(".")[0]
    return Lesson(
        node, f"{attrs.get('happened')} -> {attrs.get('next_time')}", day=str(attrs["day"]), files=tuple(files_of(attrs)),
        when=str(attrs.get("applies_when") or ""), overruled_by=tuple(one for one in behind if one), place=from_home(log_folder / f"{day}.md"),
        project=str(attrs.get("project") or ""))


def _read_source(
    ctx: KBContext, view: CheckedView, raw: Mapping[str, Any], there: Mapping[str, Mapping[str, Any]], facts: Mapping[str, Mapping[str, Any]], known: _Known,
) -> None:
    """All of its files, as they are on the disk now: an edit holds without an index. `there`: its rows, which know what cannot be read."""
    folder, src = LessonFolder(Path(ctx.kb_dir)), resolve_source(raw, str(ctx.kb_dir), ctx.fs)
    place = Path(src.location)
    at = lambda name: from_home(place if place.is_file() else place / name)
    in_force = [one for one, attrs in there.items() if not attrs.get("corrected_by")]
    try:
        names = folder.list_files(src)
    except OSError as exc:
        known.not_read.append(not_read(from_home(place), str(exc), len(in_force)))
        return
    file_of = {
        key.removeprefix("node:"): str(json.loads(proof[0]["locator_json"]).get("doc_id"))
        for key, proof in view.full.evidence_of([f"node:{one}" for one in in_force]).items() if proof}
    found: set[str] = set()
    failed = {}
    for name in names:
        try:
            data = folder.read(src, name)
        except OSError as exc:
            failed[name] = str(exc)
            continue
        found |= _read_file(ctx, view, raw, at(name), data, there.keys(), facts, known)
    for name in sorted(failed.keys() | set(file_of.values()) - set(names)):
        missing = sum(file == name and one not in found for one, file in file_of.items())
        if missing or name in failed:
            known.not_read.append(not_read(at(name), failed.get(name, NOT_HERE), missing))


def _read_file(
    ctx: KBContext, view: CheckedView, raw: Mapping[str, Any], place: str, data: bytes, rows: Collection[str], facts: Mapping[str, Mapping[str, Any]],
    known: _Known,
) -> set[str]:
    """Adds the lessons of one file that may be shown; returns the ids of the rows of all that stand there."""

    @functools.cache
    def deleted() -> Collection[str]:
        with ctx.codec.look(str(ctx.dump_dir)) as seen:
            return frozenset(seen.deletions().keys())

    settings = json.loads(str(raw["settings_json"] or "{}"))
    there = read_lessons(data, place=place, project=str(settings.get("project") or ""))
    found, lines = set(), [one.line for one in there.unread]
    for lesson in there.lessons:
        node = f"{OF_A_FILE}{raw['name']}.{lesson.id}"
        found.add(node)
        if node in facts:
            known.marks[place, lesson.id] = _mark(facts[node])
        elif f"node:{node}" in view.refuted or node not in rows and f"node:{node}" in deleted():
            continue
        elif find_personal(lesson.raw, ctx.cfg.personal.patterns):  # the index has not seen these words yet, or left them out
            lines.append(lesson.line)
            continue
        known.lessons.append(lesson)
    if lines:
        known.not_read.append(left_out(place, sorted(lines), command(ctx.named, "index")))
    return found


# ---- what is printed ----------------------------------------------------------------------------


@dataclass(frozen=True)
class _Printer:
    ctx: KBContext
    view: CheckedView
    known: _Known
    now: date
    own: OwnLog | ApartLog
    asked: tuple[str, ...] = ()  # the files of the work

    @functools.cached_property
    def _adapters(self) -> dict[str, Any]:
        return make_evidence_adapters(self.ctx.kb_dir)

    @functools.cached_property
    def _sources(self) -> dict[str, dict[str, Any]]:
        with self.ctx.codec.look(str(self.ctx.dump_dir), "source") as unit:
            return {str(raw["name"]): raw for raw in own_sources(unit.find("source"))}

    def _line(self, node: str) -> tuple[str, int]:
        """The text of a line of a day, from its file, and where it stands there."""
        proof = min(self.view.current.evidence_of([f"node:{node}"])[f"node:{node}"], key=lambda one: int(one["seq"]))
        kind, where, anchor = str(proof["kind"]), json.loads(proof["locator_json"]), json.loads(proof["anchor_json"])
        src = resolve_source(self._sources[str(proof["source"])], str(self.ctx.kb_dir), self.ctx.fs)
        text = self._adapters[self.ctx.pack.adapter_of(kind)].read(src, Locator(kind, where), Anchor(kind, anchor))
        if sha256_text(text) != anchor["sha256"]:
            raise CannotIndex("the log was changed while it was read; ask again")
        return text, int(where["line"])

    def lesson(self, one: Lesson, compare: bool = True) -> str:
        """All that is said of one lesson. `compare`: ask git whether its files changed since."""
        mark = self.known.marks.get((one.place, one.id), "")
        attrs: Mapping[str, Any] = {"project": one.project, "files": ", ".join(one.files), "day": one.day}
        if of_a_day := one.id.startswith(OF_A_LINE):
            attrs = self.known.lines.attrs[one.id]
            text, number = self._line(one.id)
            lines = [text.rstrip(), original(f"{one.place}:{number}", str(attrs["line_id"]), mark)]
        else:
            lines = [one.raw, original(f"{one.place}:{one.line}", one.id, mark, one.held_by)]
        if of_a_day and one.id in self.known.lines.proposed:
            lines.append(f"  고치자는 제안입니다: {', '.join(one.overruled_by)}")
        elif one.overruled_by:
            lines.append(f"  NOT in force: overruled by {', '.join(one.overruled_by)}")
        lines += self._proposals(one.id) if of_a_day else self._beside(one)
        lines += [f"  {note}" for note in _look_again(attrs, self.own, self.now.isoformat(), self.ctx.named, self.asked)] if compare else []
        return as_it_stands("\n".join(lines))

    def _beside(self, one: Lesson) -> list[str]:
        """The lesson of the user that this one of a file wants to overrule, or what an AI proposes in place of this one."""
        if one.overruled_by:
            return []
        there = {other.id: other for other in self.known.lessons if other.project == one.project and not other.id.startswith(OF_A_LINE)}
        users = [(old, there.get(old)) for old in one.proposes]
        return [
            *(only_proposed(old.sentence if old else "", name) for name, old in users if not (old and old.overruled_by)),
            *(an_ai_proposes(new.sentence, new.id) for new in there.values() if one.id in new.proposes and not new.overruled_by)]

    def _proposals(self, node: str) -> list[str]:
        lines = self.known.lines
        return [
            f"  고치자는 제안, {grade_badge(lines.facts[other]) if lines.facts[other].get('confidence') == 'confirmed' else lines.badge}: "
            f"{lines.attrs[other].get('next_time')} `{other}`"
            for other in lines.proposed if other != node and lines.holds_for(other) == node]


def _clone_around(place: Path) -> str:
    """The clone that a file or folder lies in, for one in a worktree the clone that this belongs to; "" for none."""
    found = checkout_of(place)
    if found is None:
        return ""
    top, shared = found
    return str(shared.parent if shared.name == ".git" else top)


def _clone_at_hand(files: Iterable[str], *, worktree: bool = False) -> str:
    """The clone in which the files of the work lie, or will. The folder of the command alone says nothing: it may be the one of this program."""
    for name in files:
        try:
            place = Path.cwd() / expanded_path(name)
            if place.exists() or len(Path(name).parts) > 1 and place.parent.is_dir():
                if worktree:
                    if checkout := checkout_of(place):
                        return str(checkout[0])
                elif found := _clone_around(place):
                    return found
        except (OSError, RuntimeError, ValueError):  # a name that no file can have, or a folder that is closed to this user
            continue
    return ""


def _name_of(folder: str) -> str:
    """What `repos add` calls a clone when nobody says a name."""
    return unicodedata.normalize("NFC", Path(folder).name)


def _clone_called(name: str, files: Iterable[str]) -> str:
    """The clone of this project, when the files of the work or the folder of the command lie in it; else a place to fill in."""
    return next((one for one in (_clone_at_hand(files), _clone_around(Path.cwd())) if one and _name_of(one) == name), FOLDER)


def _file_projects(ctx: KBContext, clone: str) -> set[str]:
    """Projects whose registered lesson files lie in this git clone."""
    if not clone:
        return set()
    found: set[str] = set()
    for raw in sources_of_lessons(ctx):
        settings = json.loads(str(raw.get("settings_json") or "{}"))
        project = str(settings.get("project") or "")
        if not project:
            continue
        source = resolve_source(raw, str(ctx.kb_dir), ctx.fs)
        if (folder := _clone_around(Path(source.location))) and os.path.samefile(folder, clone):
            found.add(project)
    return found


def _auto_project(ctx: KBContext) -> str:
    """A unique registered project for the current clone, or empty when it is unclear."""
    clone = _clone_around(Path.cwd())
    if not clone:
        return ""
    known = settings_of(ctx)
    matches = {repo.name for repo in known.repos if _is_the_clone(repo.folder, clone)} | _file_projects(ctx, clone)
    return next(iter(matches)) if len(matches) == 1 else ""


def project_for_question(ctx: KBContext, project: str, all_projects: bool) -> str:
    """An explicit project, or the unique project of this clone unless all were requested."""
    return project or ("" if all_projects else _auto_project(ctx))


def _to_register(named: str | None, folder: str, name: str, *, gone: bool = False) -> list[str]:
    """The commands. A name belongs to one folder, so one that is gone is taken away first."""
    more = ["--name", name] if name and name != _name_of(folder) else []
    return [*([command(named, "repos", "remove", name)] if gone else []), command(named, "repos", "add", folder, *more)]


def _is_the_clone(folder: str, clone: str) -> bool:
    """Whether a registered folder is this clone or a worktree of it, in whatever letters it was typed."""
    try:
        return Path(folder).is_dir() and os.path.samefile(_clone_around(Path(folder)) or folder, clone)
    except OSError:
        return False


def _can_be_read(folder: str) -> bool:
    try:
        return bool(top_of(folder))
    except (OSError, RuntimeError, SourceUnreachableError):
        return False


def _peer_folders(ctx: KBContext, own: OwnLog, names: set[str]) -> dict[str, set[str]]:
    """Only local sources of listed wikis whose identity and folder permissions still match."""
    found: dict[str, set[str]] = {}
    try:
        listed = read_list()
    except ValueError:
        return found
    for entry in listed:
        kb = Path(entry.path)
        try:
            if kb == ctx.kb_dir or own.apart_at(kb) or linked_folders(kb):
                continue
            identity = read_identity(kb)
            if (identity.id, identity.name) != (entry.id, entry.name):
                continue
            cfg = ctx.fs.read_kb_config(str(kb))
            codec = make_codec(cfg.codec, first=RowsFirst(lambda: None, NO_PACK))
            with codec.look_at_some(str(kb / "dumps"), "source") as unit:
                sources = own_sources(unit.find("source"))
            for row in sources:
                location = str(row["location"])
                if row["kind"] in ("web", LESSONS) or not is_read(row) or "://" in location or not location:
                    continue
                place = Path(ctx.fs.place_here(str(kb), location))
                if not may_read(kb, place) or own.apart_at(place) or not place.is_dir():
                    continue
                checkout = checkout_of(place)
                if not checkout or any(not may_read(kb, folder) or own.apart_at(folder) for folder in checkout):
                    continue
                root = str(checkout[0])
                for name in names & {str(row["name"]), _name_of(root)}:
                    found.setdefault(name, set()).add(root)
        except (ValueError, OSError, RuntimeError, StoreUnreadableError, SourceUnreachableError):
            continue
    return found


def _for_files(ctx: KBContext, asked: Asked, names: set[str]) -> OwnLog | ApartLog:
    """Temporary lookups for this request. Never replace an explicit registration, even one that is away."""
    own = settings_of(ctx)
    missing = {name for name in names if name and not own.repo(name)}
    if not missing:
        return own
    if not asked.files:
        clone = _clone_around(Path.cwd())
        project_matches = _file_projects(ctx, clone)
        if clone and asked.project in project_matches:
            common = _clone_around(Path(clone)) or clone
            return replace(own, repos=(*own.repos, OwnRepo(asked.project, common)))
        return own
    repos = list(own.repos)
    here = _clone_at_hand(asked.files, worktree=True)
    if here:
        common = _clone_around(Path(here)) or here
        logs = read_own_log()
        if any(logs.apart_at(Path(place)) != (own if isinstance(own, ApartLog) else None) for place in (here, common)):
            return own
        name = asked.project or _name_of(common)
        if name in missing and (common == here or _can_be_read(common)) and _can_be_read(here):
            repos.append(OwnRepo(name, here))
    elif isinstance(own, OwnLog):
        for name, folders in _peer_folders(ctx, own, missing).items():
            if len(folders) == 1 and _can_be_read(folder := next(iter(folders))):
                repos.append(OwnRepo(name, folder))
    return replace(own, repos=tuple(repos))


def _never_compared(ctx: KBContext, asked: Asked) -> list[str]:
    """What the log cannot say about the files of this work. Said where no lesson is shown; beside each one that is, `_look_again` says it."""
    here, project = _clone_at_hand(asked.files), asked.project
    if here and (log := read_own_log().apart_at(Path(here))) and log != settings_of(ctx):
        return not_compared(f"{from_home(Path(here))} belongs to the log {log.name}; ask again in that folder, without --kb", [])
    own = _for_files(ctx, asked, {project or _name_of(here)})
    folder = here or _clone_called(project, ())
    if project:
        meant = [one for one in own.repos if one.name == project]
    else:
        meant = [one for one in own.repos if not here or _is_the_clone(one.folder, here)]
    name = project or _name_of(here)
    closed = [one for one in meant or own.repos if (meant or one.name == name) and not _can_be_read(one.folder)]
    if closed:
        away = [one.name for one in closed if not Path(one.folder).is_dir()]
        return not_compared(f"the registered folder of {shown(', '.join(one.name for one in closed), 1000)} cannot be read",
                            [line for one in away for line in _to_register(ctx.named, folder, one, gone=True)], in_powershell(folder))
    if meant:
        return []
    what = f"{shown(project, 1000) if project else from_home(Path(here))} is not registered" if own.repos and name else "no clone is registered"
    return not_compared(f"{what} on this computer", _to_register(ctx.named, folder, project), in_powershell(folder))


def _look_again(attrs: Mapping[str, Any], own: OwnLog | ApartLog, now: str, named: str | None, asked: Sequence[str]) -> list[str]:
    """What a reader must know before trusting a lesson. Whether its files were compared is always said: silence would read as "still holds"."""
    check, files = "아직 맞는지 확인하세요", files_of(attrs)
    notes = [f"주의: {attrs['check_on']}에 다시 보기로 한 교훈입니다"] if str(attrs.get("check_on") or "9") <= now else []
    name = str(attrs.get("repo") or attrs.get("project") or "")
    if not files:
        return [*notes, "파일: 비교 안 함 (적힌 파일 없음)"]
    if not name:
        return [*notes, "파일: 비교 안 함 (모든 프로젝트의 교훈이라 비교할 폴더가 정해지지 않음)"]
    repo = own.repo(name)
    if repo is None:
        return [*notes, f"파일: 비교 안 함 (이 컴퓨터에 {name} 폴더가 등록되지 않음)", *(f"등록: {line}" for line in _to_register(named, _clone_called(name, asked), name))]
    try:
        since = changed_since(repo.folder, files, str(attrs["day"]), [one for part in str(attrs.get("commits") or "").split(",") if (one := part.strip())])
    except (OSError, RuntimeError, SourceUnreachableError):
        away, new = _to_register(named, _clone_called(name, asked), name, gone=True)
        return [*notes, f"파일: 비교 못 함 (등록된 {name} 폴더를 읽을 수 없음)", *([] if Path(repo.folder).is_dir() else [f"먼저: {away}", f"등록: {new}"])]
    found = [*([f"적은 뒤 바뀜 ({', '.join(since.changed)})"] if since.changed else []), *([f"{name}에 없음 ({', '.join(since.gone)})"] if since.gone else [])]
    return [*notes, f"파일: {'; '.join(found)}. {check}" if found else "파일: 적은 뒤 바뀐 커밋 없음"]


def _warn_of_changed(ctx: KBContext, changed: Iterable[Lesson]) -> None:
    if ids := [one.id for one in changed]:
        print(f"WARN log: {len(ids)} lesson(s) left out, their line changed or is gone ({', '.join(ids[:3])}): {command(ctx.named, 'index')}", file=sys.stderr)


def _of_project(lessons: Iterable[Lesson], project: str) -> list[Lesson]:
    """Those of the project and those for every project."""
    return [one for one in lessons if not project or one.project in ("", project)]


def _changed_that_matter(changed: Sequence[Lesson], behind: Collection[Lesson], asked: Asked) -> list[Lesson]:
    """Those that fit as the rows have them, and those that overruled a lesson that fits."""
    fits = {fit.lesson.id for fit in fitting([replace(one, overruled_by=()) for one in changed], asked.words, asked.files).fits}
    named = {newer for one in (*behind, *(x for x in changed if x.id in fits)) for newer in one.overruled_by}
    return [one for one in changed if not asked.names_work or one.id in fits | named]


def print_lessons(ctx: KBContext, log_folder: Path, asked: Asked, now: date, *, more: str = "", silent: bool = False) -> int:
    """Prints the lessons that fit and returns how many do. `more`: how the others are seen. `silent`: nothing is said where none fits."""
    with checked_view(ctx) as view:
        known = _read(ctx, view, log_folder)
        lessons, changed = _of_project(known.lessons, asked.project), _of_project(known.changed, asked.project)
        lessons = [one for one in lessons if one.id not in asked.without]
        lessons = _without_promoted(known, lessons, Path.cwd())
        proposed = known.lines.proposed
        since = ""
        if asked.names_work:
            found = fitting(lessons, asked.words, asked.files)
            chosen, behind = [fit.lesson for fit in found.fits], [one for one in found.behind if one.id not in proposed]
            if found.cut:
                print("note so long a text was not compared whole: its beginning and its end count")
        else:
            chosen, behind = list(holding(lessons)), [one for one in lessons if one.overruled_by and one.id not in proposed]
        in_force = len(holding(lessons))
        if asked.every or asked.never_shown:
            chosen.sort(key=lambda one: one.day, reverse=True)
        if asked.never_shown:
            noted = shown_lately(now)
            since = min((one.day for one in noted), default=now.isoformat())
            chosen, behind = [one for one in chosen if one.id not in {x.id for x in noted}], []
        _warn_of_changed(ctx, _changed_that_matter(changed, behind, asked))
        counts = Counts(len(chosen), in_force, len({one.place for one in lessons}), len(behind))
        if silent and not chosen:
            return 0
        most, letters = (asked.limit, None) if asked.limit else (EVERY, None) if asked.every else (MOST_SHOWN, MOST_LETTERS)
        names = {str(known.lines.attrs.get(one.id, {}).get("repo") or one.project) for one in chosen[:most]}
        printer = _Printer(ctx, view, known, now, _for_files(ctx, asked, names), asked.files)
        texts = [printer.lesson(one, compare=not asked.every) for one in chosen[:most]]
        room = with_room(texts, most, letters)
        if asked.names_work and not chosen:
            words = " ".join([asked.words, *(Path(name.replace("\\", "/")).stem for name in asked.files)])
            if asked.files:
                for line in _never_compared(ctx, asked):
                    print(line)
            print("\n".join(nothing_fits(counts, alone(lessons, words), command(ctx.named, "lessons", "--all"))))
        else:
            print(never_shown_line(counts, room, since) if asked.never_shown else fitting_line(counts, room, more) if asked.names_work else listed_line(counts, room))
        for text in texts[:room]:
            print(text)
        if hidden := overflow_index(chosen, room):
            print(hidden)
        if asked.every and room:
            print(f"The files of these lessons were not compared; {command(ctx.named, 'lessons', '--id', '<id>')} does that.")
        for said in known.not_read:
            print(said)
        if known.doubles.found and not silent:
            print(open_doubles_line(known.doubles.count, command(ctx.named, "index")))
        if not (asked.every or asked.never_shown):
            _note(chosen[:room], now)
    return len(chosen)


def _note(lessons: Iterable[Lesson], now: date) -> None:
    try:
        note_shown([one.id for one in lessons], now)
    except OSError as exc:  # the lessons were shown all the same
        print(f"WARN log: it could not be noted that these lessons were shown: {exc}", file=sys.stderr)


def print_one(ctx: KBContext, log_folder: Path, wanted: str, now: date) -> None:
    """One lesson by its id, also one that is not in force any more."""
    wanted = wanted.removeprefix("^")
    with checked_view(ctx) as view:
        known = _read(ctx, view, log_folder)
        attrs = known.lines.attrs

        def is_meant(one: Lesson) -> bool:
            return wanted == one.id or one.id in attrs and wanted == str(attrs[one.id]["line_id"])

        found = [one for one in known.lessons if is_meant(one)]
        _warn_of_changed(ctx, filter(is_meant, known.changed))
        printer = _Printer(ctx, view, known, now, settings_of(ctx))
        for one in found:
            print(printer.lesson(one))
        if not found:
            for said in known.not_read:
                print(said)
            raise CannotIndex(f"no lesson that may be shown has the id {shown(wanted)}; all of them: {command(ctx.named, 'lessons', '--all')}")
        _note(found, now)


def print_clusters(ctx: KBContext, log_folder: Path, project: str) -> None:
    with checked_view(ctx) as view:
        known = _read(ctx, view, log_folder)
    _warn_of_changed(ctx, (one for one in known.changed if not project or one.project == project))
    promoted = {one.id for one in known.lessons} - {
        one.id for one in _without_promoted(known, list(known.lessons), Path.cwd())
    }
    for line in render_clusters(clusters(known.lines, project=project, excluded=promoted)):
        print(line)


def _promotion_lesson(known: _Known, one: Lesson) -> Lesson:
    if attrs := known.lines.attrs.get(one.id):
        return replace(one, sentence=str(attrs.get("next_time") or one.sentence))
    return one


def _skill_texts(project: Path) -> dict[SkillSource, str]:
    result = {}
    for source in skill_sources(project):
        try:
            if source.path.stat().st_size <= 256_000:
                text = source.path.read_bytes().decode("utf-8")
                if "<!-- Generated by " not in text:
                    result[source] = text
        except (OSError, UnicodeError):
            continue
    return result


def _without_promoted(known: _Known, lessons: list[Lesson], project: Path) -> list[Lesson]:
    texts = _skill_texts(project)
    candidates: dict[str, list[str]] = {}
    for text in texts.values():
        ids = {part.partition(" -->")[0] for part in text.split("<!-- gungye-wiki-lesson:")[1:] if " -->" in part}
        for id_ in ids:
            candidates.setdefault(id_, []).append(text)
    return [one for one in lessons if not any(promotion_is_present(text, _promotion_lesson(known, one)) for text in candidates.get(one.id, ()))]


def _promote_skill(ctx: KBContext, args: Namespace, lesson: Lesson, texts: dict[SkillSource, str], skill: str) -> int:
    from gungye_wiki.application.skill_provenance_uc import promote_sentence
    from scripts._log_apart import belongs_elsewhere, only_for_this_one

    if lesson.project and project_for_question(ctx, "", False) != lesson.project:
        raise ValueError("open the lesson's registered project to promote a project lesson")
    candidates = [one for one in texts if one.name == skill and (not lesson.project or not one.shared)]
    if not candidates:
        raise ValueError("skill source was not found in the allowed scope")
    target = candidates[0]  # skill_sources orders shared roots first, then project source roots
    if why := only_for_this_one(ctx, target.path):
        raise ValueError(why)
    if target.shared and (lesson.files or project_words(lesson.sentence)):
        raise ValueError("a lesson naming project files or packs cannot go into a shared skill")
    if why := belongs_elsewhere(ctx, (lesson.sentence,), (target.path, *lesson.files)):
        raise ValueError(why)
    if find_personal(lesson.sentence, ctx.cfg.personal.patterns) or find_values(lesson.sentence):
        raise ValueError("the lesson contains personal words or a value that must not be shared")
    if args.apply and not args.yes:
        raise ValueError("applying requires --yes")
    if args.sync and (not args.apply or not target.shared):
        raise ValueError("--sync requires applying to a skillshare source")
    path = str(target.path)
    before = texts[target]
    rewrite = promote_sentence(ctx.fs, path, before, lesson, line=args.line, apply=args.apply)
    status = "in a skill" if args.apply else "preview"
    print(f"{status} {lesson.id} -> {path}, bytes {rewrite.before} -> {rewrite.after} ({rewrite.after - rewrite.before:+d})")
    if not args.apply:
        for line in unified_diff(before.splitlines(keepends=True), rewrite.text.splitlines(keepends=True), fromfile=path, tofile=path):
            print(line, end="" if line.endswith("\n") else "\n\\ No newline at end of file\n")
    if target.shared and (rewrite.written or args.sync):
        if code := sync_skillshare(target.owner):
            print(f"skillshare sync exited {code}", file=sys.stderr)
            return 1
    return 0


def skill_review(ctx: KBContext, folder: Path, project: str, args: Namespace) -> int:
    from gungye_wiki.domain.lesson_doubles import Instruction, audit_lessons
    from gungye_wiki.domain.skill_provenance import instruction_lines

    here = Path.cwd()
    texts = _skill_texts(here)
    for one in skills_kept_out(here):
        repair = shown(shlex.join(["chmod", "go-w", *map(str, one.writable)]), 4000)
        print(f"WARN log: the skill {shown(one.name)} is left out: group or others can write what it is made of. Repair: {repair}", file=sys.stderr)
    with checked_view(ctx) as view:
        known = _read(ctx, view, folder)
    lessons = list(holding(_of_project(known.lessons, project)))
    if args.promote:
        lesson_id, skill = args.promote
        found = [one for one in lessons if one.id == lesson_id or one.id.rsplit(".", 1)[-1] == lesson_id]
        if len(found) != 1:
            raise ValueError("name one active lesson by its id")
        return _promote_skill(ctx, args, _promotion_lesson(known, found[0]), texts, skill)
    if args.apply or args.yes or args.line or args.sync:
        raise ValueError("--apply, --yes, --line and --sync apply to --promote")
    active = [_promotion_lesson(known, one) for one in _without_promoted(known, lessons, here)]
    instructions = [Instruction(source.name, line, sentence) for source, text in texts.items() for line, sentence in instruction_lines(text)]
    root = Path(top_of(str(here)) or here)
    for path in rule_sources(here):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        label = path.relative_to(root).as_posix() if path.is_relative_to(root) else from_home(path)
        instructions.extend(Instruction(label, line, sentence) for line, sentence in instruction_lines(text))
    result = audit_lessons(active, instructions)
    if args.json:
        print(json.dumps(asdict(result), ensure_ascii=False))
    else:
        for label, id_, kind in result.conflicts:
            print(f"{label} <-> lesson:{id_} {kind} (heuristic)")
        for first, second in result.duplicates:
            print(f"lesson:{first} <-> lesson:{second} near-duplicate (heuristic)")
        for id_ in result.scope:
            print(f"lesson:{id_} shared scope names a project path or pack (heuristic)")
        for entry in result.candidates:
            print(f"{entry.count} lessons ({', '.join(entry.lessons)}): {entry.skill or 'new skill'}")
        if not result.complete:
            print("comparison limit reached")
    return 0


def warn_different(ctx: KBContext, folder: Path, project: str, sentence: str) -> None:
    from gungye_wiki.domain.log_lessons import instruction_difference

    with checked_view(ctx) as view:
        lessons = holding(_of_project(_read(ctx, view, folder).lessons, project))
    for one in lessons:
        existing = one.sentence.split(" -> ", 1)[-1]
        if instruction_difference(existing, sentence) in ("contradiction", "different"):
            print(f"warning: lesson:{one.id} says something similar but differs. Use --instead if it is superseded.", file=sys.stderr)
