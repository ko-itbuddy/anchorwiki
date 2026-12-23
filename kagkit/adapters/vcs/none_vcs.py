"""Plain-folder VersionControl adapter using content SHA-256 as version."""

from __future__ import annotations

import hashlib
from pathlib import Path

from kagkit.adapters.fs import is_closed
from kagkit.adapters.vcs.inside import inside
from kagkit.adapters.vcs.source_files import read_text
from kagkit.domain.model import Source
from kagkit.domain.not_seen import FOLDER_CLOSED


class NoneVersionControl:
    name = "none"

    def _base(self, src: Source) -> Path:
        return Path(src.location).resolve()

    def fetch(self, src: Source) -> tuple[bool, str]:
        base = self._base(src)
        if is_closed(base):  # its content would look empty, and be taken for read
            return False, FOLDER_CLOSED
        if not base.exists():
            return False, f"source path missing: {base}"
        return True, self.head(src)

    def head(self, src: Source, branch: str | None = None) -> str:
        base = self._base(src)
        h = hashlib.sha256()
        if base.is_file():
            h.update(base.name.encode("utf-8"))
            h.update(b"\0")
            h.update(base.read_bytes())
        else:
            for p in sorted(inside(base, base.rglob("*"))):
                if p.is_file() and "__pycache__" not in p.parts and p.name != ".git":
                    h.update(p.relative_to(base).as_posix().encode("utf-8"))
                    h.update(b"\0")
                    try:
                        h.update(p.read_bytes())
                    except OSError:  # whoever reads this file reports it; the others still have a version
                        h.update(b"\0unreadable")
                    h.update(b"\0")
        return h.hexdigest()[:16]

    def is_ancestor(self, src: Source, sha: str, branch: str | None = None) -> bool:
        return self._base(src).exists()

    def ancestry(self, src: Source, sha: str, branch: str | None = None) -> bool | None:
        return None  # a plain folder has no history

    def show(self, src: Source, sha: str, rel_path: str) -> str:
        base = self._base(src)
        target = base if base.is_file() else (base / rel_path).resolve()
        if not target.is_relative_to(base):
            raise ValueError(f"path leaves the source: {rel_path!r}")
        return read_text(target)

    def resolve(self, src: Source, sha: str, rel_path: str) -> str:
        return rel_path  # a plain folder has no repository its paths could start from

    def has_nested(self, src: Source, sha: str) -> bool:
        return False

    def is_misread(self, src: Source, sha: str, rel_path: str, blob: str) -> bool:
        return False

    def last_changes(self, src: Source, sha: str, blobs: dict[str, str]) -> dict[str, str]:
        return {}

    def blob_sha(self, src: Source, sha: str, rel_path: str) -> str:
        text = self.show(src, sha, rel_path)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def prefetch(self, src: Source, sha: str, paths: list[str]) -> None:
        """Files on this machine are read where they are needed."""

    def list_files(self, src: Source, sha: str | None = None) -> list[str]:
        base = self._base(src)
        if base.is_file():
            return [base.name]
        if not base.is_dir():
            return []
        return sorted(
            p.relative_to(base).as_posix()
            for p in inside(base, base.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts and p.name != ".git"
        )
