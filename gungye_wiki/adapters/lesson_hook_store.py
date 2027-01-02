"""Read trusted lesson originals, cache parses, and store per-session history."""

from __future__ import annotations

import json
import shlex
import stat
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, fields, replace
from datetime import date
from pathlib import Path

from gungye_wiki.adapters.ai_session import session_here
from gungye_wiki.adapters.ai_skills import holders
from gungye_wiki.adapters.cache._paths import default_cache_dir
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.lesson_folder import LessonFolder
from gungye_wiki.adapters.lesson_places import files_for, read_lesson_places
from gungye_wiki.adapters.lessons_shown import claim_shown, clear_session_shown as _clear_shown, shown_lately
from gungye_wiki.adapters.own_log import read_own_log
from gungye_wiki.adapters.program import starter
from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.vcs.trust import only_mine
from gungye_wiki.domain.lesson_files import Lesson, read_lessons
from gungye_wiki.domain.lesson_list import ListedFiles
from gungye_wiki.domain.lesson_page import Holding
from gungye_wiki.domain.lessons_shown import history_cell
from gungye_wiki.domain.not_seen import only_open

_CACHE_FORM = 1
_ROOT = Path(__file__).resolve().parents[2]  # the copy of the program that runs
_LESSON_FIELDS = {field.name: field.type for field in fields(Lesson)}
_SCALAR_TYPES = {"str": str, "int": int, "bool": bool}

def _places(
    cwd: str, home: Path | None = None, env: Mapping[str, str] | None = None,
) -> tuple[str, list[ListedFiles]]:
    folder = Path(cwd)
    try:
        apart = read_own_log(home=home, env=env).apart_at(folder)
    except ValueError:
        return "", []  # corrupt work-log.toml fails closed so main log never touches an apart folder
    listed = read_lesson_places(apart.name if apart else "", home=home, env=env)
    return (listed.kb, files_for(listed, folder)) if listed else ("", [])


def _original_files(
    kb: str, places: Sequence[ListedFiles], *, home: Path | None = None, env: Mapping[str, str] | None = None,
) -> Iterator[tuple[ListedFiles, Path]]:
    guard = LessonFolder(Path(kb)) if kb else None
    for entry in places:
        try:
            if not isinstance(entry.place, str):
                continue
            place = Path(entry.place)
            if not place.is_absolute() or is_link(place):
                continue
            if guard is not None and guard.why_closed(place, home=home, env=env):
                continue
            for name in LessonFolder.names_at(place):
                file = place / name if place.is_dir() else place
                if not is_link(file) and file.is_file():
                    only_open(str(file), str(file.resolve()))
                    yield entry, file
        except (OSError, ValueError, TypeError):
            continue


def _cache_records(file: Path) -> dict[str, object]:
    try:
        if not (only_mine(file) and only_mine(file.parent)) or is_link(file) or not file.is_file():
            return {}
        data = json.loads(file.read_bytes())
        if isinstance(data, dict) and data.get("form") == _CACHE_FORM and isinstance(data.get("files"), dict):
            return data["files"]
    except (OSError, ValueError):
        pass
    return {}


def _cached(entry: object, stamp: list[int]) -> tuple[Lesson, ...] | None:
    if not isinstance(entry, dict) or entry.get("stamp") != stamp:
        return None
    records = entry.get("lessons")
    if not isinstance(records, list):
        return None
    lessons: list[Lesson] = []
    for record in records:
        if not isinstance(record, dict) or record.keys() != _LESSON_FIELDS.keys():
            return None
        values = record.copy()
        for name, kind in _LESSON_FIELDS.items():
            value = record[name]
            if kind == "tuple[str, ...]":
                if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) for item in value):
                    return None
                values[name] = tuple(value)
            elif type(value) is not _SCALAR_TYPES.get(str(kind)):
                return None
        lessons.append(Lesson(**values))
    return tuple(lessons)


def _file_stamp(file: Path) -> list[int]:
    info = file.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise OSError(f"{file} is not a regular file")
    return [info.st_mtime_ns, info.st_size]


def _save_cache(file: Path, entries: dict[str, object]) -> None:
    def keep(before: str) -> str:
        try:
            data = json.loads(before)
            known = data.get("files") if isinstance(data, dict) and data.get("form") == _CACHE_FORM else {}
        except ValueError:
            known = {}
        return json.dumps({"form": _CACHE_FORM, "files": {**(known if isinstance(known, dict) else {}), **entries}})

    try:
        if not is_link(file) and (not file.exists() or only_mine(file) and only_mine(file.parent)):
            LocalFS().change_private(str(file), keep)
    except (OSError, ValueError):
        pass


def _lessons(cwd: str) -> list[Lesson]:
    kb, places = _places(cwd)
    if not places:
        return []
    cache_file = default_cache_dir() / "lessons" / "index-cache.json"
    cache = _cache_records(cache_file)
    refreshed: dict[str, object] = {}
    lessons: list[Lesson] = []
    for entry, file in _original_files(kb, places):
        path = str(file)
        try:
            stamp = _file_stamp(file)
            parsed = _cached(refreshed.get(path, cache.get(path)), stamp)
            if parsed is None:
                parsed = read_lessons(LessonFolder.read_at(file), place=path).lessons
                if _file_stamp(file) == stamp:
                    refreshed[path] = {"stamp": stamp, "lessons": [asdict(lesson) for lesson in parsed]}
            lessons.extend(replace(lesson, place=path, project=entry.project)
                           for lesson in parsed if lesson.id not in entry.hidden)
        except (OSError, ValueError):
            continue
    if refreshed:
        _save_cache(cache_file, refreshed)
    return lessons


def _shell_paths(text: str) -> Iterator[str]:
    for posix in (True, False) if "\\" in text else (True,):
        lexer = shlex.shlex(text, posix=posix, punctuation_chars=True)
        lexer.whitespace_split = True
        try:
            for word in lexer:
                path = word.strip("\"'")
                if not path.startswith("-") and any(mark in path for mark in ("/", "\\", ".")):
                    yield path
        except ValueError:
            continue


class LocalLessonHookStore:
    def original_files(self, cwd: str, home: str | None, env: Mapping[str, str] | None) -> Iterator[str]:
        home_path = Path(home) if home else None
        kb, places = _places(cwd, home_path, env)
        yield from (str(file) for _, file in _original_files(kb, places, home=home_path, env=env))

    def read(self, cwd: str) -> Sequence[Lesson]:
        return _lessons(cwd)

    def current_session(self) -> str:
        return session_here()

    def shown(self, today: date, session_id: str, helper: str) -> set[str]:
        who = (session_id, history_cell(helper))
        return {row.id for row in shown_lately(today) if (row.conversation, row.agent) == who}

    def claim(self, ids: Sequence[str], today: date, session_id: str, helper: str) -> set[str]:
        return claim_shown(ids, today, session_id, helper)

    def held(self, lessons: Sequence[Lesson], agent: str, cwd: str) -> Mapping[str, Sequence[Holding]]:
        return holders(lessons, agent, Path(cwd), [Path(one.place) for one in lessons])

    def told(self, mark: str, today: date) -> int:
        return sum(row.id == mark for row in shown_lately(today))

    def log_command(self) -> str:
        """By the starter of this copy, never by a name of PATH: there may be none, or an older one that does not know what this one says."""
        return f"{starter(_ROOT)} log"

    def clear(self, session_id: str) -> None:
        _clear_shown(session_id)

    def shell_paths(self, text: str) -> Iterator[str]:
        return _shell_paths(text)
