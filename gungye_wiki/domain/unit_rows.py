"""Which row a unit file becomes in a pack: its type, its fields, its keywords and its relation to the unit above it."""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Mapping

from gungye_wiki.domain.design_unit import DesignUnitSpec, sanitize_unit_slug
from gungye_wiki.domain.pack_schema import FieldSpec, RelSpec

_OF_ITS_KIND = ("component", "page", "ticket")
_ELSE = ("screen", "page", "ticket")
_BELOW = ("contains", "uses_component")


def type_of_unit(unit_kind: str, types: Collection[str]) -> str | None:
    """None when the pack has no type for units."""
    if unit_kind in _OF_ITS_KIND and unit_kind in types:
        return unit_kind
    return next((name for name in _ELSE if name in types), None)


def fields_of_unit(spec: DesignUnitSpec, fields: Mapping[str, FieldSpec]) -> dict[str, object]:
    """What the unit says for the fields of its type. A field that the type requires is never left out."""
    said: dict[str, object] = {
        "unit_id": spec.unit_id,
        "origin_url": spec.origin_url or None,
        "file_key": spec.file_key or None,
        "node_id": spec.node_id or None,
        "page_id": spec.page_id or None,
        "space_key": spec.space_key or None,
        "ticket_key": spec.ticket_key or None,
        "status": spec.ticket_status or None,
        "state": spec.ticket_state or None,
        "width": spec.image_width if spec.image_width > 0 else None,
        "height": spec.image_height if spec.image_height > 0 else None,
        "unit_kind": spec.unit_kind,
        "version": spec.version,
    }
    found: dict[str, object] = {}
    for name, wanted in fields.items():
        value = said.get(name)
        if value is None and wanted.required:
            value = "" if wanted.field_type == "text" else 0
        if name in said or wanted.required:
            found[name] = value
    return found


def keyword_key(keyword: str) -> str:
    """The key of a concept that only a unit names."""
    try:
        slug = sanitize_unit_slug(keyword).lower()
    except ValueError:
        slug = hashlib.sha256(keyword.lower().encode("utf-8")).hexdigest()[:12]
    return f"kw.{slug}"


def relation_below(above: str, below: str, rels: Mapping[str, RelSpec]) -> str | None:
    """The relation from a unit to one that names it as its parent, by their types. None when the pack allows none."""
    return next((name for name in _BELOW if name in rels and rels[name].allows(above, below)), None)
