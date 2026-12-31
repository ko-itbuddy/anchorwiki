"""Walk a repository directory and load only the files a reader wants. Read-only."""

from __future__ import annotations

import hashlib
import io
import os
from collections.abc import Collection
from pathlib import Path

from gungye_wiki.adapters.cache.roblox_asset_cache import RobloxAssetCache
from gungye_wiki.adapters.cache.unity_asset_cache import UnityAssetCache
from gungye_wiki.adapters.call_graph.roblox_assets import (
    ASSET_LANGUAGES, MANIFEST_LANGUAGE, XML_LANGUAGE, asset_key, project_blob, project_inventory,
)
from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.call_graph.unity_assets import unity_diagnostics
from gungye_wiki.adapters.call_graph.unity_map import unity_blob, unity_key
from gungye_wiki.domain.code_files import SKIPPED_FOLDERS, is_test
from gungye_wiki.domain.key_files import named
from gungye_wiki.domain.roblox_project import annex_pointer, project_marker, vendor_path, vendor_script, wally_roots
from gungye_wiki.domain.route_map import Unread
from gungye_wiki.domain.unity_project import unity_project, unity_vendor
from gungye_wiki.ports.route_map import SourceFiles, Wants

MAX_CODE_BYTES = 1_000_000
MIN_LOCAL_ASSET_BYTES = 64 * 1024
_ROBLOX_LANGUAGES = ASSET_LANGUAGES | {MANIFEST_LANGUAGE}


def skip_reason(
    rel: str, readers: tuple[Wants, ...], *, roblox: bool = True, unity: bool = False,
) -> tuple[str, str]:
    """(language, "") for a file to read, ("", reason code) for one to leave out."""
    *folders, _ = rel.split("/")
    language = next((
        found for reader in readers
        if (found := reader.language(rel)) and (roblox or found not in _ROBLOX_LANGUAGES)
        and (unity or found != "unity")
    ), None)
    if SKIPPED_FOLDERS.intersection(folders):
        return "", "excluded_directory"
    if language in _ROBLOX_LANGUAGES | {"luau", "rojo"} and vendor_path(rel):
        return "", "excluded_directory"
    if unity and unity_vendor(rel):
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


def has_project_marker(paths: Collection[str]) -> bool:
    return any(
        project_marker(path) and not vendor_path(path) and not SKIPPED_FOLDERS.intersection(path.split("/")[:-1])
        for path in paths
    )


class LocalSourceTree:
    def __init__(
        self, asset_cache: RobloxAssetCache | None = None, unity_cache: UnityAssetCache | None = None,
    ) -> None:
        self.asset_cache = asset_cache
        self.unity_cache = unity_cache

    def load(self, repo: str, root: str, readers: tuple[Wants, ...]) -> SourceFiles:
        loaded = SourceFiles()
        base = Path(root)

        def skip(name: str, reason: str) -> None:
            loaded.unread.append(Unread(repo, name, reason))

        if is_link(base):
            skip(".", "symlink")
            return loaded

        def failed(error: OSError) -> None:
            skip(os.path.relpath(error.filename, base), "unreadable_directory")

        inventory: set[str] = set()
        candidates: dict[str, bytes | None] = {}
        for folder, directories, names in os.walk(base, onerror=failed):
            here = Path(folder)
            kept = []
            for directory in sorted(directories):
                rel = (here / directory).relative_to(base).as_posix() + "/"
                if is_link(here / directory):
                    skip(rel, "symlink")
                    continue
                inventory.add(rel)
                if directory in SKIPPED_FOLDERS:
                    skip(rel, "excluded_directory")
                else:
                    kept.append(directory)
            directories[:] = kept
            for name in sorted(names):
                path = here / name
                rel = path.relative_to(base).as_posix()
                pointer = None
                if is_link(path):
                    pointer = _local_annex(path)
                    if pointer is None:
                        skip(rel, "symlink")
                        continue
                inventory.add(rel)
                candidates[rel] = pointer
        indexed = wally_roots(inventory)
        roblox = has_project_marker(candidates)
        unity = unity_project({path for path, pointer in candidates.items() if pointer is None})
        for rel, pointer in candidates.items():
            language, reason = skip_reason(rel, readers, roblox=roblox, unity=unity)
            if reason:
                skip(rel, reason)
                continue
            try:
                text, reason = self._read_local(base / rel, rel, language, pointer)
            except OSError:
                skip(rel, "unreadable_file")
                continue
            if reason:
                skip(rel, reason)
            elif language == "luau" and vendor_script(rel, indexed, text=text):
                skip(rel, "excluded_directory")
            else:
                loaded.files[rel], loaded.languages[rel] = text, language
        project_inventory(loaded.files, inventory)
        if unity:
            loaded.unread.extend(unity_diagnostics(repo, loaded.files, inventory))
        return loaded

    def _read_local(self, path: Path, name: str, language: str, pointer: bytes | None) -> tuple[str, str]:
        if language == "unity":
            return self._unity_local(path, name, pointer)
        if pointer is not None:
            return (project_blob(name, io.BytesIO(pointer)), "") if language in ASSET_LANGUAGES else ("", "symlink")
        if is_link(path):
            return "", "symlink"
        with path.open("rb") as stream:
            if language not in ASSET_LANGUAGES:
                return text_or_reason(stream.read(MAX_CODE_BYTES + 1))
            if language != XML_LANGUAGE or self.asset_cache is None:
                return project_blob(name, stream), ""
            if not MIN_LOCAL_ASSET_BYTES <= os.fstat(stream.fileno()).st_size <= MAX_CODE_BYTES:
                return project_blob(name, stream), ""
            content = stream.read(MAX_CODE_BYTES + 1)
            if not MIN_LOCAL_ASSET_BYTES <= len(content) <= MAX_CODE_BYTES:
                stream.seek(0)
                return project_blob(name, stream), ""
            key = asset_key(name, "100644", hashlib.sha256(content).hexdigest())
            if (cached := self.asset_cache.get(key)) is not None:
                return cached, ""
            text = project_blob(name, io.BytesIO(content))
            self.asset_cache.put(key, text)
            return text, ""

    def _unity_local(self, path: Path, name: str, pointer: bytes | None) -> tuple[str, str]:
        if pointer is not None:
            return unity_blob(name, io.BytesIO(pointer), lambda: len(pointer)), ""
        if is_link(path):
            return "", "symlink"
        with path.open("rb") as stream:
            info = os.fstat(stream.fileno())
            if self.unity_cache is None or name.lower().endswith(".meta") or info.st_size < MIN_LOCAL_ASSET_BYTES:
                return unity_blob(name, stream, lambda: info.st_size), ""
            stamp = _unity_stamp(info)
            key = unity_key(name, "local", stamp)
            if (cached := self.unity_cache.get(key)) is not None:
                return cached, ""
            text = unity_blob(name, stream, lambda: info.st_size)
            if _unity_stamp(os.fstat(stream.fileno())) == stamp:
                self.unity_cache.put(key, text)
            return text, ""


def _unity_stamp(info: os.stat_result) -> str:
    # Reading may update the access time without changing the asset.
    return f"{info.st_dev}:{info.st_ino}:{info.st_size}:{info.st_mtime_ns}:{info.st_ctime_ns}"


def _local_annex(path: Path) -> bytes | None:
    try:
        if path.is_symlink() and annex_pointer(target := os.fsencode(os.readlink(path))):
            return target
    except OSError:
        pass
    return None
