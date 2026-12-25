"""Load the files a reader wants from one commit of each source, never from the working tree."""

from __future__ import annotations

from collections.abc import Collection, Mapping

from kagkit.adapters.route_map.source_tree import skip_reason, text_or_reason
from kagkit.adapters.vcs.git_vcs import GitVersionControl
from kagkit.domain.code_files import is_sensitive
from kagkit.domain.model import Source
from kagkit.domain.route_map import Unread
from kagkit.domain.table_named import runs
from kagkit.ports.route_map import SourceFiles, Wants


_AT_ONCE = 500  # files whose text is held at the same time


class CommitSourceTree:
    def __init__(self, vcs: GitVersionControl, sources: Mapping[str, tuple[Source, str]]) -> None:
        self.vcs, self.sources = vcs, sources

    def naming(self, repo: str, words: Collection[str]) -> dict[str, str]:
        """Every committed file that holds one of these texts, in any letters, and that something may run. "" for one that is not opened, see `is_sensitive`."""
        src, sha = self.sources[repo]
        wanted = [word.lower().encode() for word in words]
        paths = [path for path in self.vcs.list_files(src, sha) if runs(path)] if wanted else []
        found = {path: "" for path in paths if is_sensitive(path.rpartition("/")[2])}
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
        for name in self.vcs.list_files(src, sha):
            language, reason = skip_reason(name, readers)
            if reason:
                loaded.unread.append(Unread(repo, name, reason))
            else:
                wanted[name] = language
        contents = self.vcs.read_files(src, sha, list(wanted))
        for name, language in wanted.items():
            if name not in contents:
                loaded.unread.append(Unread(repo, name, "symlink"))
                continue
            text, reason = text_or_reason(contents[name])
            if reason:
                loaded.unread.append(Unread(repo, name, reason))
            else:
                loaded.files[name], loaded.languages[name] = text, language
        return loaded
