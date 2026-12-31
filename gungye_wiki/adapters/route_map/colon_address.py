"""An address that writes its parameters as `:name`, as the NestJS and Express readers meet it, cut into its parts."""

from __future__ import annotations

from gungye_wiki.domain.route_map import PARAM, Path, split_path
from gungye_wiki.domain.signs import is_word


def _is_parameter(segment: str) -> bool:
    """`:id`, `:id([0-9]+)`"""
    name, bracket, pattern = segment[1:].partition("(")
    return segment.startswith(":") and is_word(name) and (not bracket or pattern.endswith(")"))


def colon_segments(written: str) -> Path | None:
    """None when a parameter takes several parts of an address, or only a piece of one."""
    found = tuple(PARAM if _is_parameter(s) else s for s in split_path(written))
    return None if any(s != PARAM and set(":*?(){}+") & set(s) for s in found) else found
