"""Plain-folder VersionControl adapter using content SHA-256 as version."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from os.path import exists, isdir, isfile  # those of Path stop with an error below a closed folder
from pathlib import Path

from kagkit.adapters.any_link import is_link
from kagkit.adapters.fs import is_closed
from kagkit.adapters.vcs.inside import inside
from kagkit.adapters.vcs.source_files import read_text
from kagkit.domain.model import Source
from kagkit.domain.not_seen import FOLDER_CLOSED


class NoneVersionControl:
    name = "none"

    def _base(self, src: Source) -> Path:
        return Path(src.location).resolve()

    @staticmethod
    def _below(base: Path, closed: list[Path]) -> Iterator[Path]:
        """All that is below this folder. `closed` gets the folders that this user may not list or not enter."""
        for folder, below, names in os.walk(base, onerror=lambda error: closed.append(Path(error.filename))):
            if (below or names) and not os.access(folder, os.X_OK):  # the names alone: not even which of them are folders is sure
                closed.append(Path(folder))
                below.clear()
                continue
            yield from (Path(folder, name) for name in (*below, *names))
            below[:] = [name for name in below if not is_link(Path(folder, name))]

    def closed_folders(self, src: Source) -> list[str]:
        base = self._base(src)
        closed: list[Path] = []
        for _ in self._below(base, closed):
            pass
        return sorted(p.relative_to(base).as_posix() for p in closed if p != base)

    def fetch(self, src: Source) -> tuple[bool, str]:
        base = self._base(src)
        if is_closed(base) or isdir(base) and not os.access(base, os.R_OK | os.X_OK):  # its content would look empty, and be taken for read
            return False, FOLDER_CLOSED
        if not exists(base):
            return False, f"source path missing: {base}"
        return True, self.head(src)

    def head(self, src: Source, branch: str | None = None) -> str:
        base = self._base(src)
        h = hashlib.sha256()
        if isfile(base):
            h.update(base.name.encode("utf-8"))
            h.update(b"\0")
            h.update(base.read_bytes())
        else:
            closed: list[Path] = []
            for p in sorted(inside(base, self._below(base, closed))):
                if p.is_file() and "__pycache__" not in p.parts and p.name != ".git":
                    h.update(p.relative_to(base).as_posix().encode("utf-8"))
                    h.update(b"\0")
                    try:
                        h.update(p.read_bytes())
                    except OSError:  # whoever reads this file reports it; the others still have a version
                        h.update(b"\0unreadable")
                    h.update(b"\0")
            for p in sorted(closed):  # not the same state as a folder without files
                h.update(p.relative_to(base).as_posix().encode("utf-8") + b"/\0unreadable\0")
        return h.hexdigest()[:16]

    def is_ancestor(self, src: Source, sha: str, branch: str | None = None) -> bool:
        return exists(self._base(src))

    def ancestry(self, src: Source, sha: str, branch: str | None = None) -> bool | None:
        return None  # a plain folder has no history

    def show(self, src: Source, sha: str, rel_path: str) -> str:
        base = self._base(src)
        target = base if isfile(base) else (base / rel_path).resolve()
        if not target.is_relative_to(base):
            raise ValueError(f"path leaves the source: {rel_path!r}")
        return read_text(target)

    def resolve(self, src: Source, sha: str, rel_path: str) -> str:
        return rel_path  # a plain folder has no repository its paths could start from

    def has_nested(self, src: Source, sha: str) -> bool:
        return False

    def is_misread(self, src: Source, sha: str, rel_path: str, blob: str) -> bool:
        return False

    def prefix(self, src: Source) -> str:
        return ""

    def submodules(self, src: Source, sha: str) -> dict[str, str]:
        return {}

    def last_changes(self, src: Source, sha: str, blobs: dict[str, str]) -> dict[str, str]:
        return {}

    def branch_read(self, src: Source) -> str:
        return ""

    def blob_sha(self, src: Source, sha: str, rel_path: str) -> str:
        text = self.show(src, sha, rel_path)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def prefetch(self, src: Source, sha: str, paths: list[str]) -> None:
        """Files on this machine are read where they are needed."""

    def list_files(self, src: Source, sha: str | None = None) -> list[str]:
        base = self._base(src)
        if isfile(base):
            return [base.name]
        if not isdir(base):
            return []
        return sorted(
            p.relative_to(base).as_posix()
            for p in inside(base, self._below(base, []))
            if p.is_file() and "__pycache__" not in p.parts and p.name != ".git"
        )
