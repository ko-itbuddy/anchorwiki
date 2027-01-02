"""What moving lessons into skills reads and writes on this computer: the files of lessons, the sources of skills, and git about both."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path

from gungye_wiki.adapters.ai_skills import source_files
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.lesson_folder import LessonFolder
from gungye_wiki.adapters.lesson_hook_store import LocalLessonHookStore
from gungye_wiki.adapters.lessons_shown import note_shown, shown_lately
from gungye_wiki.adapters.vcs.git_env import run_git
from gungye_wiki.adapters.vcs.own_clone import ask_clone
from gungye_wiki.domain.lessons_shown import Shown


def _ignored(file: Path) -> bool:
    # git takes no literal pathspec here. A file of a skill or rule has no name that would be read as a pattern of another one.
    return run_git(file.parent, ["check-ignore", "-q", "--", file.name], {"GIT_LITERAL_PATHSPECS": "0"}).returncode == 0


class LocalLessonMoveStore(LocalLessonHookStore):
    def history(self, today: date) -> list[Shown]:
        return shown_lately(today)

    def note(self, marks: Sequence[str], today: date) -> None:
        note_shown(marks, today, session_id="")  # of no conversation: a reset of one keeps them

    def kept_by_git(self, place: str) -> bool:
        file = Path(place).resolve()
        return bool(ask_clone(str(file.parent), "ls-files", "-z", "--", file.name))

    def sources(self, name: str, cwd: str) -> list[tuple[str, str]]:
        """Without the copies that git ignores: a program made them, and the next time it writes over them."""
        return [(str(file), text) for file, text in source_files(name, Path(cwd)) if not _ignored(file)]

    def change(self, place: str, change: Callable[[bytes], bytes]) -> None:
        file = Path(place)
        before = LessonFolder.read_at(file)
        if not LocalFS().exchange_bytes(place, before, change(before)):
            raise ValueError("it changed in the meantime")
