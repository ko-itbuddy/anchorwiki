"""Whether Java code may name its tables in classes; a plain text search that needs no parser."""

from __future__ import annotations

import re
from collections.abc import Mapping

_ENTITY, _TABLE = re.compile(r"@(?:[\w.]+\.)?Entity\b"), re.compile(r"@(?:[\w.]+\.)?Table\b")


def names_tables(files: Mapping[str, str]) -> bool:
    return any(
        "RelationalPathBase" in source or bool(_ENTITY.search(source) and _TABLE.search(source))
        for name, source in files.items() if name.endswith(".java"))
