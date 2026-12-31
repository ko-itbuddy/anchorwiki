"""Load the files a reader wants from one commit of each source, never from the working tree."""

from __future__ import annotations

import io

from collections.abc import Collection, Mapping

from gungye_wiki.adapters.cache.roblox_asset_cache import RobloxAssetCache
from gungye_wiki.adapters.cache.unity_asset_cache import UnityAssetCache
from gungye_wiki.adapters.call_graph.roblox_assets import ASSET_LANGUAGES, asset_key, project_blob, project_inventory
from gungye_wiki.adapters.call_graph.unity_assets import unity_diagnostics
from gungye_wiki.adapters.call_graph.unity_map import unity_blob, unity_key
from gungye_wiki.adapters.route_map.source_tree import MAX_CODE_BYTES, has_project_marker, skip_reason, text_or_reason
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl
from gungye_wiki.domain.key_files import named
from gungye_wiki.domain.model import Source
from gungye_wiki.domain.roblox_project import ROBLOX_KINDS, annex_pointer, project_file, vendor_script, wally_roots
from gungye_wiki.domain.route_map import Unread
from gungye_wiki.domain.table_named import runs
from gungye_wiki.ports.route_map import SourceFiles, Wants


_AT_ONCE = 500  # files whose text is held at the same time
_MIN_UNITY_BLOB_BYTES = 16 * 1024


class CommitSourceTree:
    def __init__(
        self, vcs: GitVersionControl, sources: Mapping[str, tuple[Source, str]],
        asset_cache: RobloxAssetCache | None = None,
        unity_cache: UnityAssetCache | None = None,
    ) -> None:
        self.vcs, self.sources = vcs, sources
        self.asset_cache = asset_cache
        self.unity_cache = unity_cache

    def naming(self, repo: str, words: Collection[str]) -> dict[str, str]:
        """Every committed file that holds one of these texts, in any letters, and that something may run. "" for one that is not opened, see `named`."""
        src, sha = self.sources[repo]
        wanted = [word.lower().encode() for word in words]
        paths = [path for path in self.vcs.list_files(src, sha) if runs(path)] if wanted else []
        found = {path: "" for path in paths if named(path)}
        opened = [path for path in paths if path not in found]
        for start in range(0, len(opened), _AT_ONCE):
            for path, content in self.vcs.read_files(src, sha, opened[start:start + _AT_ONCE]).items():
                small = content.lower()
                if any(word in small for word in wanted):
                    found[path] = content.decode("utf-8", "replace")
        return found

    def load(self, repo: str, root: str, readers: tuple[Wants, ...]) -> SourceFiles:
        """`root` is not used: the source and its commit are known by name."""
        src, sha = self.sources[repo]
        loaded = SourceFiles()
        wanted: dict[str, str] = {}
        paths = set(self.vcs.list_files(src, sha))
        indexed = wally_roots(paths)
        roblox = src.kind in ROBLOX_KINDS or has_project_marker(paths)
        unity = src.kind == "unity" or self.vcs.is_unity_project(src, sha, paths)
        for name in sorted(paths):
            language, reason = skip_reason(name, readers, roblox=roblox, unity=unity)
            if reason:
                loaded.unread.append(Unread(repo, name, reason))
            else:
                wanted[name] = language
        assets = {name for name, language in wanted.items() if language in ASSET_LANGUAGES or language == "unity"}
        rojo = any(project_file(name) for name in wanted)
        objects = self.vcs.map_objects(src, sha, paths if rojo else assets)
        names = list(wanted)
        for start in range(0, len(names), _AT_ONCE):
            chunk = names[start:start + _AT_ONCE]
            contents = self.vcs.read_map_files(src, sha, [name for name in chunk if name not in assets], MAX_CODE_BYTES)
            for name in chunk:
                if name in assets:
                    text, reason = self._asset(src, name, objects.get(name), unity=wanted[name] == "unity")
                elif name in contents:
                    content = contents[name]
                    text, reason = ("", "too_large") if content is None else text_or_reason(content)
                else:
                    text, reason = "", "symlink"
                if reason:
                    loaded.unread.append(Unread(repo, name, reason))
                elif wanted[name] == "luau" and vendor_script(name, indexed, text=text):
                    loaded.unread.append(Unread(repo, name, "excluded_directory"))
                else:
                    loaded.files[name], loaded.languages[name] = text, wanted[name]
        if rojo:
            def mountable(path: str) -> bool:
                obj = objects.get(path)
                if obj is None:
                    return False
                mode, blob = obj
                if mode != "120000" or path in loaded.files:
                    return True
                if path in assets:
                    return False  # Already checked while loading.
                try:
                    with self.vcs.stream_blob(src, blob) as stream:
                        return annex_pointer(stream.read(4097))
                except (OSError, RuntimeError, ValueError):
                    return False

            project_inventory(loaded.files, paths, mountable=mountable)
        if unity:
            loaded.unread.extend(unity_diagnostics(repo, loaded.files, paths))
        return loaded

    def _asset(self, src: Source, name: str, obj: tuple[str, str] | None, *, unity: bool = False) -> tuple[str, str]:
        if obj is None:
            return "", "symlink"
        mode, blob = obj
        cache = self.unity_cache if unity else self.asset_cache
        size = None
        if mode == "120000" or (unity and name.lower().endswith(".meta")):
            cache = None
        if unity and cache is not None:
            try:
                size = self.vcs.map_blob_size(src, blob)
            except (OSError, RuntimeError, ValueError):
                pass  # a cached projection may still be available
            if size is not None and 0 <= size < _MIN_UNITY_BLOB_BYTES:
                cache = None
        key = unity_key(name, mode, blob) if unity else asset_key(name, mode, blob)
        if cache is not None and (cached := cache.get(key)) is not None:
            return cached, ""
        try:
            with self.vcs.stream_blob(src, blob) as stream:
                if mode == "120000":
                    target = stream.read(4097)
                    if not annex_pointer(target):
                        return "", "symlink"
                    stream = io.BytesIO(target)
                if unity:
                    text = unity_blob(name, stream, lambda: size if size is not None else self.vcs.map_blob_size(src, blob))
                else:
                    text = project_blob(name, stream)
        except (OSError, RuntimeError, ValueError):
            return "", "unreadable_file"
        if cache is not None:
            cache.put(key, text)
        return text, ""
