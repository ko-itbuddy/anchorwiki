"""Walk a repository directory and load only the files a reader wants. Read-only."""

from __future__ import annotations

import io
import os
from pathlib import Path

from kagkit.adapters.call_graph.roblox_assets import ASSET_LANGUAGES, MANIFEST_LANGUAGE, project_blob, project_inventory
from kagkit.adapters.system.any_link import is_link
from kagkit.domain.code_files import SKIPPED_FOLDERS, is_test
from kagkit.domain.key_files import named
from kagkit.domain.roblox_project import annex_pointer, vendor_path
from kagkit.domain.route_map import Unread
from kagkit.ports.route_map import SourceFiles, Wants

MAX_CODE_BYTES = 1_000_000


def skip_reason(rel: str, readers: tuple[Wants, ...]) -> tuple[str, str]:
    """(language, "") for a file to read, ("", reason code) for one to leave out."""
    *folders, _ = rel.split("/")
    language = next((found for r in readers if (found := r.language(rel))), None)
    if SKIPPED_FOLDERS.intersection(folders):
        return "", "excluded_directory"
    if language in ASSET_LANGUAGES | {MANIFEST_LANGUAGE, "luau", "rojo"} and vendor_path(rel):
        return "", "excluded_directory"
    if language is None:
        return "", "no_reader"
    if is_test(rel):
        return "", "test_file"
    if named(rel):
        return "", "sensitive_name"
    return language, ""


def text_or_reason(content: bytes) -> tuple[str, str]:
    """(text, "") or ("", reason code); line ends become `\\n`, as everywhere in the KB."""
    if len(content) > MAX_CODE_BYTES:
        return "", "too_large"
    try:
        return content.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n"), ""
    except UnicodeDecodeError:
        return "", "not_utf8"


class LocalSourceTree:
    def load(self, repo: str, root: str, readers: tuple[Wants, ...]) -> SourceFiles:
        loaded = SourceFiles()
        base = Path(root)
        inventory: set[str] = set()

        def skip(name: str, reason: str) -> None:
            loaded.unread.append(Unread(repo, name, reason))

        def failed(error: OSError) -> None:
            skip(os.path.relpath(error.filename, base), "unreadable_directory")

        for folder, directories, names in os.walk(base, onerror=failed):
            here = Path(folder)
            kept = []
            for directory in sorted(directories):
                rel = (here / directory).relative_to(base).as_posix() + "/"
                inventory.add(rel)
                if directory in SKIPPED_FOLDERS or vendor_path(rel + "file"):
                    skip(rel, "excluded_directory")
                elif is_link(here / directory):
                    skip(rel, "symlink")
                else:
                    kept.append(directory)
            directories[:] = kept
            for name in sorted(names):
                path = here / name
                rel = path.relative_to(base).as_posix()
                inventory.add(rel)
                language, reason = skip_reason(rel, readers)
                text = ""
                if not reason:
                    try:
                        text, reason = _read_local(path, rel, language)
                    except OSError:
                        reason = "unreadable_file"
                if reason:
                    skip(rel, reason)
                else:
                    loaded.files[rel], loaded.languages[rel] = text, language
        project_inventory(loaded.files, inventory)
        return loaded


def _read_local(path: Path, name: str, language: str) -> tuple[str, str]:
    if is_link(path):
        if path.is_symlink() and language in ASSET_LANGUAGES and annex_pointer(target := os.fsencode(os.readlink(path))):
            return project_blob(name, io.BytesIO(target)), ""
        return "", "symlink"
    if language in ASSET_LANGUAGES:
        with path.open("rb") as stream:
            return project_blob(name, stream), ""
    with path.open("rb") as stream:
        return text_or_reason(stream.read(MAX_CODE_BYTES + 1))
