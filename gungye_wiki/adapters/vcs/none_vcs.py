"""Plain-folder VersionControl adapter using content SHA-256 as version."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterator
from os.path import exists, isdir, isfile  # those of Path stop with an error below a closed folder
from pathlib import Path

from gungye_wiki.adapters.fs import is_closed
from gungye_wiki.adapters.system import names_here
from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.system.may_open import can_list
from gungye_wiki.adapters.vcs import annex_fill
from gungye_wiki.adapters.vcs.inside import annex_link_target, honoured_stand_in, inside
from gungye_wiki.adapters.vcs.source_files import read_bytes, read_text, read_text_limited
from gungye_wiki.domain.model import Source
from gungye_wiki.domain.not_seen import FOLDER_CLOSED
from gungye_wiki.domain.stand_in import annex_pointer_message


class NoneVersionControl:
    name = "none"

    def cited_commit_state(self, src: Source, sha: str) -> str:
        return ""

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
        if is_closed(base) or isdir(base) and not (can_list(base) and os.access(base, os.X_OK)):  # its content would look empty, and be taken for read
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

    def real_path(self, src: Source, rel_path: str) -> str:
        try:
            base = Path(src.location).resolve(strict=True)
            if isfile(base):
                return base.name if rel_path == base.name else ""
            return (base / rel_path).resolve(strict=True).relative_to(base).as_posix()
        except (OSError, RuntimeError, ValueError):
            return ""

    def show(self, src: Source, sha: str, rel_path: str) -> str:
        base = self._base(src)
        if not isfile(base):
            raw = base / rel_path
            names_here.refuse(raw)  # Windows gives the resolved path in the letters of the file that is there
            if why := annex_fill.fault_left(raw):
                raise RuntimeError(why)
            if raw.parent.resolve().is_relative_to(base) and (link_target := annex_link_target(raw)):
                return link_target
        target = base if isfile(base) else (base / rel_path).resolve()
        if not target.is_relative_to(base):
            raise ValueError(f"path leaves the source: {rel_path!r}")
        return read_text(target, src.opens_by_name)

    def annex_message(self, src: Source, rel_path: str, stand_in: str, from_a_file: bool) -> str:
        base = self._base(src)
        folder, file = (base.parent, base) if isfile(base) else (base, base / rel_path)
        said = annex_pointer_message(rel_path, stand_in, from_a_file, annex_fill.why_left(file), annex_fill.real_place(folder))
        return said if honoured_stand_in(folder, stand_in) else str(said)

    def show_limited(self, src: Source, sha: str, rel_path: str, most_bytes: int) -> str | None:
        base = self._base(src)
        if not isfile(base):
            raw = base / rel_path
            names_here.refuse(raw)
            if raw.parent.resolve().is_relative_to(base) and (link_target := annex_link_target(raw)):
                return None if len(link_target.encode("utf-8")) > most_bytes else link_target
        target = base if isfile(base) else (base / rel_path).resolve()
        if not target.is_relative_to(base):
            raise ValueError(f"path leaves the source: {rel_path!r}")
        return read_text_limited(target, most_bytes)

    def file_size(self, src: Source, rel_path: str) -> int:
        return self._target(src, rel_path).stat().st_size

    def show_bytes(self, src: Source, sha: str, rel_path: str) -> bytes:
        return read_bytes(self._target(src, rel_path), src.opens_by_name)

    def _target(self, src: Source, rel_path: str) -> Path:
        base = self._base(src)
        if not isfile(base):
            names_here.refuse(base / rel_path)
        target = base if isfile(base) else (base / rel_path).resolve()
        if not target.is_relative_to(base):
            raise ValueError(f"path leaves the source: {rel_path!r}")
        return target

    def show_doc(self, src: Source, sha: str, rel_path: str) -> str:
        """Read a document from disk, extracting Markdown text for supported education and office formats."""
        from gungye_wiki.adapters.doc_formats import extract_document_text, normalize_text_doc
        from gungye_wiki.domain.doc_formats import is_binary_doc, is_extra_doc

        if is_binary_doc(rel_path):
            raw = self.show_bytes(src, sha, rel_path)
            if raw.startswith(b"version https://git-lfs.github.com/spec/v1"):
                return raw.decode("utf-8", "replace")
            return extract_document_text(rel_path, raw)
        content = self.show(src, sha, rel_path)
        return normalize_text_doc(rel_path, content) if is_extra_doc(rel_path) else content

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

    def prefetch_all(self, src: Source, files: dict[str, list[str]]) -> None:
        """Local files need no prefetch."""

    def list_files(self, src: Source, sha: str | None = None) -> list[str]:
        base = self._base(src)
        if isfile(base):
            return [base.name]
        if not isdir(base):
            return []
        entries = list(self._below(base, []))
        annex: list[Path] = []
        rest: list[Path] = []
        for p in entries:
            if "__pycache__" not in p.parts and p.name != ".git" and p.parent.resolve().is_relative_to(base) and annex_link_target(p):
                annex.append(p)
            else:
                rest.append(p)
        found = [
            p.relative_to(base).as_posix()
            for p in inside(base, rest)
            if p.is_file() and "__pycache__" not in p.parts and p.name != ".git"
        ]
        found += [p.relative_to(base).as_posix() for p in annex]
        return sorted({*found, *names_here.missing_below(base)})
