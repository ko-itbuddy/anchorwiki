"""The list for the hook, beside the other settings of this user: where the lessons of their work log lie on this computer."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import replace
from pathlib import Path

from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.own_log import OwnRepo
from gungye_wiki.adapters.peers import replace_file
from gungye_wiki.adapters.vcs.push_hook import checkout_of, shared_git_folder
from gungye_wiki.adapters.vcs.trust import is_trusted, lesson_fact, make_settings_dir, only_mine, settings_dir
from gungye_wiki.domain.lesson_list import LessonList, ListedFiles, as_json, from_json


_TRIES = 5


def lesson_places_file() -> Path:
    return settings_dir() / "lesson-places.json"


def apart_places_file() -> Path:
    """The lists of the logs apart, each under its name: nothing of them stands in the list of the main log."""
    return settings_dir() / "lesson-places-apart.json"


def keep_lesson_places(listed: LessonList, repos: Iterable[OwnRepo], apart: str = "") -> None:
    """Only places that a person accepted get into the list; without one there is no list, and the hook says nothing."""
    file, fact, repos = lesson_places_file(), lesson_fact(Path(listed.kb).resolve()), list(repos)
    accepted = tuple(replace(one, clones=_clones(one, repos)) for one in listed.files if is_trusted(Path(one.place).resolve(), fact))
    if apart:
        _keep_apart(apart, as_json(replace(listed, files=accepted)) if accepted else "")
        return
    if not accepted:
        file.unlink(missing_ok=True)
        return
    text = as_json(replace(listed, files=accepted))
    if not file.exists() or file.read_bytes() != text.encode("utf-8"):
        make_settings_dir()
        replace_file(file, text, mode=0o600)


def forget_apart(name: str) -> None:
    _keep_apart(name, "")


def _keep_apart(name: str, text: str) -> None:
    file, fs = apart_places_file(), LocalFS()
    for _ in range(_TRIES):  # another log apart may be indexed at the same moment
        before = file.read_bytes() if file.exists() else None
        lists = {one: said for one, said in _lists(before or b"{}").items() if one != name} | ({name: json.loads(text)} if text else {})
        after = (json.dumps(lists, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")
        if after == before or before is None and not lists:
            return
        if before is None:
            make_settings_dir()
        if fs.create_private(str(file), after) if before is None else fs.exchange_bytes(str(file), before, after):
            return
    raise OSError(f"{file} was changed again and again while it was written")


def _lists(data: bytes) -> dict[str, object]:
    """What cannot be read is written again, by the next index of each log."""
    try:
        found = json.loads(data)
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def read_lesson_places(
    apart: str = "", *, home: Path | None = None, env: Mapping[str, str] | None = None,
) -> LessonList | None:
    """None when there is no list, or one that somebody else could have written: it says what an AI follows."""
    name = "lesson-places-apart.json" if apart else "lesson-places.json"
    file = settings_dir(home=home, env=env) / name
    try:
        if not (only_mine(file) and only_mine(file.parent)):
            return None
        return from_json(json.dumps(_lists(file.read_bytes()).get(apart)) if apart else file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None


def files_for(listed: LessonList, folder: Path) -> list[ListedFiles]:
    """Those of the project that `folder` belongs to, in any worktree of its clone, and those for every project."""
    here = str(shared_git_folder(folder) or "")
    return [one for one in listed.files if not one.project or here in one.clones]


def _clones(files: ListedFiles, repos: Iterable[OwnRepo]) -> tuple[str, ...]:
    """The clone that the file lies in, and the one that `repos` names for the project. Found without git."""
    if not files.project:
        return ()
    folders = [Path(files.place), *(Path(repo.folder) for repo in repos if repo.name == files.project)]
    return tuple(dict.fromkeys(str(found) for folder in folders if (found := shared_git_folder(folder))))


def in_its_clone(place: Path) -> Path | None:
    """The same file in the clone, for one in a worktree beside it: a worktree goes away with its branch. None when there is no such file."""
    top, shared = checkout_of(place) or (place, place)
    if shared.name != ".git" or shared.parent == top:
        return None
    there = shared.parent / place.relative_to(top)
    return there if there.exists() else None
