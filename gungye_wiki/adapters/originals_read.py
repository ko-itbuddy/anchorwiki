"""Reads every file of the registered sources through their version control, at one commit for each."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.doc_formats import every_text, extract_document_text, pages_without_text
from gungye_wiki.domain.doc_formats import extension_of, is_binary_doc
from gungye_wiki.domain.key_files import named
from gungye_wiki.domain.model import Source
from gungye_wiki.ports.originals import NOT_TEXT, Listing, ReadFile

_AT_ONCE = 500  # files whose bytes are held at the same time
MOST_BYTES = 20_000_000  # of one text file
_ELSEWHERE = (b"version https://git-lfs.github.com/spec/", b"/annex/objects/")
_NO_READER = frozenset({".doc", ".xls", ".ppt", ".odt", ".ods", ".odp"})  # they hold words that nothing here takes out


def _document(path: str, raw: bytes) -> ReadFile:
    """Read only as far as it really was: a document that gives no text is not read."""
    try:
        text = extract_document_text(path, raw)
        if extension_of(path) == ".pdf":
            empty = pages_without_text(raw)
            beside, why = "", f"{empty} page(s) give no text" if empty else ""
        else:
            beside, why = every_text(raw), ""
    except Exception as error:  # a broken or locked document; whatever it says, nothing was read
        return ReadFile(path, None, f"the document cannot be opened ({type(error).__name__})")
    if not (text.strip() or beside.strip()):
        return ReadFile(path, None, "no text could be taken out of the document")
    return ReadFile(path, text, why, beside)


def read_as_text(path: str, raw: bytes) -> ReadFile:
    if raw.startswith(_ELSEWHERE):
        return ReadFile(path, None, "its content is kept outside the source")
    if is_binary_doc(path):
        return _document(path, raw)
    if extension_of(path) in _NO_READER:
        return ReadFile(path, None, "a document format that is not read")
    if b"\0" in raw[:8192] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return ReadFile(path, None, NOT_TEXT)
    if len(raw) > MOST_BYTES:
        return ReadFile(path, None, "too large")
    try:
        return ReadFile(path, raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n"))
    except UnicodeDecodeError:
        return ReadFile(path, None, "not UTF-8")


class RegisteredOriginals:
    def __init__(self, sources: Mapping[str, Source], vcs_by_kind: Mapping[str, Any]) -> None:
        self.sources, self.vcs_by_kind = sources, vcs_by_kind

    def _of(self, name: str) -> tuple[Source, Any]:
        src = self.sources[name]
        if (vcs := self.vcs_by_kind.get(src.kind)) is None:
            raise ValueError(f"no reader for sources of kind {src.kind!r}")
        return src, vcs

    def listed(self, name: str) -> Listing:
        src, vcs = self._of(name)
        if not src.location.startswith(("http://", "https://")) and not Path(src.location).exists():
            raise OSError("its folder is not on this computer")
        closed: list[str] = []
        if hasattr(vcs, "closed_folders"):  # a plain folder: what may not be listed would look empty, and be taken for read
            ok, why = vcs.fetch(src)  # asks the folder alone, no network
            if not ok:
                raise OSError(why)
            closed = vcs.closed_folders(src)
        commit = vcs.head(src)
        paths = tuple(vcs.list_files(src, commit))
        parts = [(folder, "another repository that this one holds; register it to have it searched")
                 for folder in sorted(vcs.submodules(src, commit))]
        parts += [(folder, "this user may not list or enter it") for folder in closed]
        return Listing(commit, paths, tuple(parts))

    def texts(self, name: str, commit: str, paths: Sequence[str]) -> Iterator[ReadFile]:
        src, vcs = self._of(name)
        for start in range(0, len(paths), _AT_ONCE):
            batch = paths[start:start + _AT_ONCE]
            opened = [path for path in batch if not named(path)]
            together = vcs.read_files(src, commit, opened) if hasattr(vcs, "read_files") else None
            for path in batch:
                yield self._one(src, vcs, commit, path, together)

    def _one(self, src: Source, vcs: Any, commit: str, path: str, together: Mapping[str, bytes] | None) -> ReadFile:
        if named(path):
            return ReadFile(path, None, "closed by its name")
        try:
            if together is not None:
                raw = together.get(path)
                return read_as_text(path, raw) if raw is not None else ReadFile(path, None, "no file (a link or another repository)")
            if hasattr(vcs, "show_bytes"):
                return read_as_text(path, vcs.show_bytes(src, commit, path))
            return ReadFile(path, vcs.show(src, commit, path))
        except (OSError, ValueError, RuntimeError) as error:
            return ReadFile(path, None, f"cannot be read ({type(error).__name__})")

    def lines(self, name: str, commit: str, path: str) -> list[str]:
        src, vcs = self._of(name)
        show = vcs.show_doc if is_binary_doc(path) and hasattr(vcs, "show_doc") else vcs.show
        return str(show(src, commit, path)).replace("\r\n", "\n").replace("\r", "\n").split("\n")
