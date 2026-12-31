"""Whether Java code names its tables in classes."""

from __future__ import annotations

from collections.abc import Mapping

from gungye_wiki.adapters.route_map.syntax import field, parse_loosely, text, walk
from gungye_wiki.domain.qualified_name import last

_MARKS = {"Entity", "Table"}


def names_tables(files: Mapping[str, str]) -> bool:
    return any(
        (name.endswith(".java") and ("RelationalPathBase" in source or _is_entity(source)))
        or (name.endswith(".xml") and "<mapper" in source and "namespace" in source)
        for name, source in files.items()
    )


def _is_entity(source: str) -> bool:
    """Also for a file with an error in it that has both words: the reader then names it as not read."""
    if not all(mark in source for mark in _MARKS):
        return False
    root = parse_loosely("java", source.encode("utf-8"))
    return root.has_error or _MARKS <= {
        last(text(field(node, "name"))) for node in walk(root) if node.type in ("annotation", "marker_annotation")}
