"""An address that writes its parameters as `:name`, as the NestJS and Express readers meet it, cut into its parts."""

from __future__ import annotations

import re

from kagkit.domain.route_map import PARAM, Path, split_path

_PARAMETER = re.compile(r":\w+(?:\([^/]*\))?")


def colon_segments(written: str) -> Path | None:
    """None when a parameter takes several parts of an address, or only a piece of one."""
    found = tuple(PARAM if _PARAMETER.fullmatch(s) else s for s in split_path(written))
    return None if any(s != PARAM and re.search(r"[:*?(){}+]", s) for s in found) else found
