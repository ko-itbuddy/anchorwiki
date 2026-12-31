"""The titles and button words of a screen, kept in the row of its file so that a search for them finds the file."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from gungye_wiki.domain.model import canonical_json
from gungye_wiki.domain.writer_rules import attrs_of

TITLES = "titles"
BUTTONS = "buttons"  # not titles: what a button says names a screen to no design


def titles_of(row: dict[str, Any]) -> tuple[str, ...]:
    return tuple(json.loads(attrs_of(row).get(TITLES) or "[]"))


def buttons_of(row: dict[str, Any]) -> tuple[str, ...]:
    return tuple(json.loads(attrs_of(row).get(BUTTONS) or "[]"))


def with_titles(row: dict[str, Any], titles: Sequence[str], buttons: Sequence[str] = ()) -> dict[str, Any]:
    """The row of a file with these words and no others. A summary taken from the file's own words stays."""
    attrs = attrs_of(row)
    plain = f"Module {attrs.get('path', '')}"

    def summary(*given: Sequence[str]) -> str:
        words = dict.fromkeys(word for some in given for word in some)
        return f"{plain}: {', '.join(words)}" if words else plain

    said = summary(titles, buttons) if row["summary"] in (plain, summary(titles_of(row), buttons_of(row))) else row["summary"]
    for name, given in ((TITLES, titles), (BUTTONS, buttons)):
        attrs.pop(name, None)
        if given:
            attrs[name] = canonical_json(list(given))
    return {**row, "summary": said, "attrs_json": canonical_json(attrs)}
