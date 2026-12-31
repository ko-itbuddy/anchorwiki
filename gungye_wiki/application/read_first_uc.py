"""Which tool is to read a file before a model may add a function or class of it."""

from __future__ import annotations

from gungye_wiki.application.code_rows import analyze_source
from gungye_wiki.application.index_uc import index_inputs
from gungye_wiki.domain.code_files import map_reads
from gungye_wiki.domain.index_type import INDEX
from gungye_wiki.domain.model import Rows, Source
from gungye_wiki.domain.node_id import new_id
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.path_pattern import path_matches
from gungye_wiki.domain.writer_rules import attrs_of
from gungye_wiki.ports.protocols import CodeAnalyzer, VersionControl


def tool_to_run_first(rows: Rows, pack: Pack, src: Source, path: str, vcs: VersionControl, analyzers: dict[str, CodeAnalyzer]) -> str:
    """ "extract", "map", or "" when no tool is left that reads the definitions of this file.

    `extract.py` draws every definition of what it parses, so its files stay its own. The map draws only what
    something links to: once it has read the source, what it left out is open. No file is open before a first read
    of its source.
    """
    index = rows.get("node", (new_id(INDEX, src.name, ""),))
    first = "extract" if index is None and INDEX in pack.node_types else ""
    if _of_extract(pack, path):
        return "extract" if tool_draws(pack, src, path, vcs, analyzers) else first
    if "route" not in pack.node_types or not map_reads(path):
        return first
    return "" if index is not None and "map" in index_inputs(attrs_of(index)) else "map"


def tool_draws(pack: Pack, src: Source, path: str, vcs: VersionControl, analyzers: dict[str, CodeAnalyzer]) -> bool:
    """`extract.py` draws the definitions of this file."""
    return _of_extract(pack, path) and not _not_parsed(src, path, vcs, analyzers)


def _of_extract(pack: Pack, path: str) -> bool:
    return any(path_matches(path, g) for r in pack.extractors if r.source_kind == "code" for g in r.globs)


def _not_parsed(src: Source, path: str, vcs: VersionControl, analyzers: dict[str, CodeAnalyzer]) -> bool:
    """The last commit holds the file and its parser cannot read it."""
    try:
        sha = vcs.head(src)
        facts = analyze_source(src, sha, [path], analyzers) if path in vcs.list_files(src, sha) else []
    except (RuntimeError, OSError):  # the run of the tool says what is wrong with the folder
        return False
    return bool(facts) and all(f.error for f in facts)
