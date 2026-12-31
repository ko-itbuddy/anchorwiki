"""What a relation says beside its two ends: why, how it stands, since when. A pack declares the fields under `[rels.X]`.

They stand in `attrs_json` of the relation, a column that a relation without values does not have: its line, its hash and its row are
those of a relation that never could have any.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from gungye_wiki.domain.redaction import mask_tree

VALUES_OF_RELATIONS = frozenset({"sqldump-5", "sqldump-6"})  # the formats whose files can hold them
COLUMN = "attrs_json"
WORD = "word"  # the field for what a service calls the link, as `tests` between two tickets
MOVE = ("the format of this knowledge base has no place for the values of a relation. Move it once, a backup is made first: "
        "uv run scripts/migrate.py --format --kb <dir>")
NOT_HERE = "the line holds values of a relation, which this format does not have: a newer program or a hand put it there"
NO_VALUES = "the values of a relation without any are left out of its line: a hand put them there"


def values_of(edge: Mapping[str, Any]) -> dict[str, Any]:
    return dict(json.loads(edge.get(COLUMN) or "{}"))


def in_words(edge: Mapping[str, Any], without: str = "") -> str:
    """`reason: API not ready; since: 2026-12-01`, masked; "" for a relation that says nothing more. The names are those of the pack,
    so the text is the same in every language."""
    said = {name: value for name, value in mask_tree(values_of(edge)).items() if name != without}
    return "; ".join(f"{name}: {str(value).lower() if isinstance(value, bool) else value}" for name, value in said.items() if value is not None)
