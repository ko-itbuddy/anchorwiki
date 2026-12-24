"""The titles of a screen, kept in the row of its file so that a search for them finds the file."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from kagkit.domain.model import canonical_json
from kagkit.domain.writer_rules import attrs_of

TITLES = "titles"


def titles_of(row: dict[str, Any]) -> tuple[str, ...]:
    return tuple(json.loads(attrs_of(row).get(TITLES) or "[]"))


def with_titles(row: dict[str, Any], titles: Sequence[str]) -> dict[str, Any]:
    """The row of a file with these titles and no others. A summary taken from the file's own words stays."""
    attrs = attrs_of(row)
    plain = f"Module {attrs.get('path', '')}"

    def summary(given: Sequence[str]) -> str:
        return f"{plain}: {', '.join(given)}" if given else plain

    said = summary(titles) if row["summary"] in (plain, summary(titles_of(row))) else row["summary"]
    attrs.pop(TITLES, None)
    if titles:
        attrs[TITLES] = canonical_json(list(titles))
    return {**row, "summary": said, "attrs_json": canonical_json(attrs)}
