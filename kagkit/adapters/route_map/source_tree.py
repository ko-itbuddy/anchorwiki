"""Walk a repository directory and load only the files a reader wants. Read-only."""

from __future__ import annotations

import os
import re
from pathlib import Path

from kagkit.domain.route_map import Unread
from kagkit.ports.route_map import RouteMapReader, SourceFiles

_SKIPPED_DIRS = frozenset(
    ".git .idea .gradle .next .nuxt node_modules vendor target build dist out coverage "
    "__pycache__ .venv".split()
)
_TEST = re.compile(r"(^|/)(__tests__|__mocks__|src/test|tests?)/|\.(test|spec)\.[cm]?[jt]sx?$")
_SENSITIVE = re.compile("sec" + "ret|creden" + "tial", re.IGNORECASE)
_MAX_BYTES = 1_000_000


def skip_reason(rel: str, readers: tuple[RouteMapReader, ...]) -> tuple[str, str]:
    """(language, "") for a file to read, ("", reason code) for one to leave out."""
    *folders, name = rel.split("/")
    language = next((found for r in readers if (found := r.language(rel))), None)
    if _SKIPPED_DIRS.intersection(folders):
        return "", "excluded_directory"
    if language is None:
        return "", "no_reader"
    if _TEST.search(rel):
        return "", "test_file"
    if _SENSITIVE.search(name):
        return "", "sensitive_name"
    return language, ""


def text_or_reason(content: bytes) -> tuple[str, str]:
    """(text, "") or ("", reason code); line ends become `\\n`, as everywhere in the KB."""
    if len(content) > _MAX_BYTES:
        return "", "too_large"
    try:
        return content.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n"), ""
    except UnicodeDecodeError:
        return "", "not_utf8"


class LocalSourceTree:
    def load(self, repo: str, root: str, readers: tuple[RouteMapReader, ...]) -> SourceFiles:
        loaded = SourceFiles()
        base = Path(root)

        def skip(name: str, reason: str) -> None:
            loaded.unread.append(Unread(repo, name, reason))

        def failed(error: OSError) -> None:
            skip(os.path.relpath(error.filename, base), "unreadable_directory")

        for folder, directories, names in os.walk(base, onerror=failed):
            here = Path(folder)
            kept = []
            for directory in sorted(directories):
                rel = (here / directory).relative_to(base).as_posix() + "/"
                if directory in _SKIPPED_DIRS:
                    skip(rel, "excluded_directory")
                elif (here / directory).is_symlink():
                    skip(rel, "symlink")
                else:
                    kept.append(directory)
            directories[:] = kept
            for name in sorted(names):
                path = here / name
                rel = path.relative_to(base).as_posix()
                language, reason = skip_reason(rel, readers)
                if not reason and path.is_symlink():
                    reason = "symlink"
                text = ""
                if not reason:
                    try:
                        too_large = path.stat().st_size > _MAX_BYTES
                        text, reason = ("", "too_large") if too_large else text_or_reason(path.read_bytes())
                    except OSError:
                        reason = "unreadable_file"
                if reason:
                    skip(rel, reason)
                else:
                    loaded.files[rel], loaded.languages[rel] = text, language
        return loaded
