"""Load the files a reader wants from one commit of each source, never from the working tree."""

from __future__ import annotations

from collections.abc import Mapping

from kagkit.adapters.route_map.source_tree import skip_reason, text_or_reason
from kagkit.adapters.vcs.git_vcs import GitVersionControl
from kagkit.domain.model import Source
from kagkit.domain.route_map import Unread
from kagkit.ports.route_map import RouteMapReader, SourceFiles


class CommitSourceTree:
    def __init__(self, vcs: GitVersionControl, sources: Mapping[str, tuple[Source, str]]) -> None:
        self.vcs, self.sources = vcs, sources

    def load(self, repo: str, root: str, readers: tuple[RouteMapReader, ...]) -> SourceFiles:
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
