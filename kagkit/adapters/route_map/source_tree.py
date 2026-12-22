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
                language = next((found for r in readers if (found := r.language(rel))), None)
                if language is None:
                    skip(rel, "no_reader")
                elif _TEST.search(rel):
                    skip(rel, "test_file")
                elif path.is_symlink():
                    skip(rel, "symlink")
                elif _SENSITIVE.search(name):
                    skip(rel, "sensitive_name")
                else:
                    try:
                        if path.stat().st_size > _MAX_BYTES:
                            skip(rel, "too_large")
                            continue
                        loaded.files[rel] = path.read_text(encoding="utf-8-sig")
                        loaded.languages[rel] = language
                    except UnicodeDecodeError:
                        skip(rel, "not_utf8")
                    except OSError:
                        skip(rel, "unreadable_file")
        return loaded
