"""Files of lessons as they lie on this computer. git is never asked about them, so an edit holds at once and no server is waited for.

Whoever can write such a file steers an AI. So only a private knowledge base reads one, and only where a person accepted its place. Every
command reads them through this class: a yes that is missing, or a knowledge base that is private no more, closes all of them at once.
"""

from __future__ import annotations

import hashlib
import os
import stat
from os.path import isdir, isfile
from pathlib import Path
from collections.abc import Mapping

from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.peers import read_identity
from gungye_wiki.adapters.vcs.git_facts import forget, once
from gungye_wiki.adapters.vcs.none_vcs import NoneVersionControl
from gungye_wiki.adapters.vcs.trust import is_trusted, lesson_fact
from gungye_wiki.domain.lesson_files import MOST_BYTES, NOT_PRIVATE, ONE_FILE, is_lesson_file
from gungye_wiki.domain.model import Source, unsafe_relpath
from gungye_wiki.domain.not_seen import ClosedByName, closed_strictly
from gungye_wiki.domain.peers import PRIVATE
from gungye_wiki.domain.source_state import REMOVED
from gungye_wiki.ports.protocols import WorkspaceFS

NOBODY = "this command does not say for which knowledge base it reads them"
NOT_ACCEPTED = "nobody has accepted on this machine yet that lessons are read there"
LINK = "it is a link; register the file that it leads to"
OUTSIDE = "it lies outside of the registered folder, or is no file of lessons"
NOT_HERE = "it is not on this computer"
TAKEN_OUT = "it was taken out of the log"


class LessonsNotRead(OSError):
    """A file of lessons that is not opened, and why. It says nothing about whether a lesson is still there."""


class LessonFolder(NoneVersionControl):
    """The files of lessons of a source, which is one such file, or a folder that holds them side by side. `kb_dir`: who reads."""

    name = "lessons"

    def __init__(self, kb_dir: Path | None = None) -> None:
        self._kb_dir = kb_dir

    def why_closed(self, place: Path, *, home: Path | None = None, env: Mapping[str, str] | None = None) -> str:
        """Why nothing may be read there, "" when it may."""
        if self._kb_dir is None:
            return NOBODY
        kb_dir = self._kb_dir.resolve()
        try:
            if read_identity(kb_dir).visibility != PRIVATE:
                return NOT_PRIVATE
        except (OSError, ValueError) as exc:
            return str(exc)
        if is_link(place):
            return LINK
        if not os.path.lexists(place):
            return NOT_HERE
        return "" if is_trusted(place.resolve(), lesson_fact(kb_dir), home=home, env=env) else NOT_ACCEPTED

    def _open(self, src: Source) -> Path:
        place = Path(src.location)
        if REMOVED in src.settings:
            raise LessonsNotRead(TAKEN_OUT)
        if closed := once(("lessons_closed", str(self._kb_dir), str(place)), lambda: self.why_closed(place)):
            raise LessonsNotRead(closed)
        return place

    def before_a_yes(self, place: Path) -> list[tuple[str, bytes]]:
        """The files there while a person is asked about this place, to tell them which lines of the log say the same. Nothing of them is shown."""
        if (closed := self.why_closed(place)) not in ("", NOT_ACCEPTED):
            raise LessonsNotRead(closed)
        return [(name, self.read_at(place / name if isdir(place) else place)) for name in self.names_at(place)]

    @staticmethod
    def names_at(place: Path) -> list[str]:
        if not isdir(place):
            return [place.name] if is_lesson_file(place.name) else []
        with os.scandir(place) as entries:  # a link is among them: it is refused with its name when it is read
            return sorted(entry.name for entry in entries if is_lesson_file(entry.name))

    def read(self, src: Source, name: str) -> bytes:
        place = self._open(src)
        if not is_lesson_file(name) or unsafe_relpath(name) or isfile(place) and name != place.name:
            raise LessonsNotRead(OUTSIDE)
        return once(("lessons", str(place), name), lambda: self.read_at(place if isfile(place) else place / name))

    @staticmethod
    def read_at(file: Path) -> bytes:
        if is_link(file):
            raise LessonsNotRead(LINK)
        if part := closed_strictly(str(file)) or closed_strictly(str(file.resolve())):
            raise ClosedByName(part)
        try:  # a named pipe would wait for ever, and a link may take the place of the file meanwhile
            handle = os.open(file, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
        except (FileNotFoundError, NotADirectoryError):
            raise LessonsNotRead(NOT_HERE) from None
        with os.fdopen(handle, "rb") as opened:
            found = os.fstat(opened.fileno())
            if not stat.S_ISREG(found.st_mode):
                raise LessonsNotRead("it is no file")
            data = opened.read(MOST_BYTES + 1) if found.st_size <= MOST_BYTES else b""
        if found.st_size > MOST_BYTES or len(data) > MOST_BYTES:
            raise LessonsNotRead(f"it has more than {MOST_BYTES} bytes; divide it into files for each month such as 2026-12.md")
        return data

    def list_files(self, src: Source, sha: str | None = None) -> list[str]:
        return self.names_at(self._open(src))

    def file_for(self, src: Source, day: str) -> str:
        """The file that a new lesson of this day belongs into: that of its month, where a folder is divided into months."""
        names = self.list_files(src)
        place = Path(src.location)
        if not isdir(place):
            return place.name
        return ONE_FILE if names == [ONE_FILE] else f"{day[:7]}.md"

    def write(self, fs: WorkspaceFS, src: Source, name: str, before: bytes | None, after: bytes) -> bool:
        """Replaces a file that still holds `before`; None: there is none yet. False: somebody else wrote there. Whoever may not read it writes nothing."""
        place = self._open(src)
        if not is_lesson_file(name) or unsafe_relpath(name) or isfile(place) and name != place.name:
            raise LessonsNotRead(OUTSIDE)
        file = place if isfile(place) else place / name
        if is_link(file):
            raise LessonsNotRead(LINK)
        try:
            return fs.create_private(str(file), after) if before is None else fs.exchange_bytes(str(file), before, after)
        except FileNotFoundError:
            raise LessonsNotRead(NOT_HERE) from None
        finally:
            forget()  # what this command has read of it does not hold any more

    def head(self, src: Source, branch: str | None = None) -> str:
        """Changes with every byte of these files; the others of the folder are not opened."""
        h = hashlib.sha256()
        for name in self.list_files(src):
            try:
                said = self.blob_sha(src, "", name)
            except OSError as exc:  # whoever reads this file tells it; the others still have a version
                said = f"not read: {exc}"
            h.update(f"{name}\0{said}\0".encode("utf-8", "surrogateescape"))
        return h.hexdigest()[:16]

    def show(self, src: Source, sha: str, rel_path: str) -> str:
        """A line that is not UTF-8 is told by whoever reads the lessons, and keeps out none of the others."""
        return self.read(src, rel_path).decode("utf-8", "surrogateescape")

    def blob_sha(self, src: Source, sha: str, rel_path: str) -> str:
        return hashlib.sha256(self.read(src, rel_path)).hexdigest()

    def fetch(self, src: Source) -> tuple[bool, str]:
        try:
            return True, self.head(src)
        except OSError as exc:
            return False, str(exc)

    def closed_folders(self, src: Source) -> list[str]:
        return []  # no folder below is entered
