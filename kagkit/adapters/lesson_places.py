"""The list for the hook, beside the other settings of this user: where the lessons of their work log lie on this computer."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path

from kagkit.adapters.own_log import OwnRepo
from kagkit.adapters.peers import replace_file
from kagkit.adapters.vcs.push_hook import checkout_of, shared_git_folder
from kagkit.adapters.vcs.trust import is_trusted, lesson_fact, make_settings_dir, only_mine, settings_dir
from kagkit.domain.lesson_list import LessonList, ListedFiles, as_json, from_json


def lesson_places_file() -> Path:
    return settings_dir() / "lesson-places.json"


def keep_lesson_places(listed: LessonList, repos: Iterable[OwnRepo]) -> None:
    """Only places that a person accepted get into the list; without one there is no list, and the hook says nothing."""
    file, fact, repos = lesson_places_file(), lesson_fact(Path(listed.kb).resolve()), list(repos)
    accepted = tuple(replace(one, clones=_clones(one, repos)) for one in listed.files if is_trusted(Path(one.place).resolve(), fact))
    if not accepted:
        file.unlink(missing_ok=True)
        return
    text = as_json(replace(listed, files=accepted))
    if not file.exists() or file.read_bytes() != text.encode("utf-8"):
        make_settings_dir()
        replace_file(file, text, mode=0o600)


def read_lesson_places() -> LessonList | None:
    """None when there is no list, or one that somebody else could have written: it says what an AI follows."""
    file = lesson_places_file()
    try:
        return from_json(file.read_text(encoding="utf-8")) if only_mine(file) and only_mine(file.parent) else None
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
